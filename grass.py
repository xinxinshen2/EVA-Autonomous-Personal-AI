"""Read-only Grass dashboard tool using the owner's normal Chrome session.
Run python grass.py --setup once to pair the local extension.
No cookie/token extraction, account changes, or arbitrary browser commands.
"""
import argparse
import json
import os
import re
import secrets
import shutil
import subprocess
from http.server import HTTPServer, BaseHTTPRequestHandler
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PAIR_FILE = ROOT / "secrets" / "grass_pairing.key"
DATA = Path(os.environ.get("EVA_DATA_DIR", ROOT / "data")) / "grass"
READY = ROOT / "secrets" / "grass_extension_enabled"
CACHE = DATA / "last_status.json"
NOTICE = DATA / "login_notice"
PORT = 8766
EXTENSION_ORIGIN = "chrome-extension://ghoojldgmffikmckceipmhjcdfmnakco"
WAIT_SECONDS = 80
COOLDOWN = 1800
LOCK = threading.Lock()
NUMBER = re.compile(r"^\s*(\d[\d,]*(?:\.\d+)?)\s*(?:points?|pts|%)?\s*$", re.I)


def result(status, **extra):
    return {"status": status, "success": status in {"ok", "partial"},
            "checked_at": int(time.time()), **extra}


def number(value):
    m = NUMBER.fullmatch(str(value))
    if not m:
        return None
    try:
        n = float(m.group(1).replace(",", ""))
        return int(n) if n.is_integer() else n
    except (ValueError, OverflowError):
        return None


def state_of(value):
    text = re.sub(r"[\s_-]+", " ", str(value).lower()).strip()
    if text in {"connected", "online", "active", "network connected", "status connected"}:
        return "connected"
    if text in {"disconnected", "offline", "inactive", "not connected", "network disconnected", "status disconnected"}:
        return "disconnected"
    return "unknown"


def points_from_text(text):
    """Only explicit labels and numeric values; never infer an earnings total."""
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    labels = {
        "epoch_points": r"epoch(?:\s+\d+)?\s+(?:total\s+)?(?:earnings|points)",
        "today_points": r"(?:today(?:'s)?\s+(?:total\s+)?(?:earnings|points)|(?:earnings|points)\s+today)",
        "epoch_network_points": r"epoch\s+network\s+(?:earnings|points)",
        "epoch_uptime_points": r"epoch\s+uptime\s+(?:earnings|points)",
        "today_network_points": r"(?:today(?:'s)?\s+network\s+(?:earnings|points)|network\s+(?:earnings|points)\s+today)",
        "today_uptime_points": r"(?:today(?:'s)?\s+uptime\s+(?:earnings|points)|uptime\s+(?:earnings|points)\s+today)",
    }
    out = {}
    for i, line in enumerate(lines):
        for key, label in labels.items():
            m = re.fullmatch(label + r"\s*:?\s*(.*)", line, re.I)
            if not m:
                continue
            value = m.group(1).strip()
            n = number(value or (lines[i+1] if i+1 < len(lines) else ""))
            if n is not None:
                out[key] = n
    return out


def parse_table(headers, rows):
    """Accept only a network table identified by its column names."""
    headers = [re.sub(r"\s+", " ", h.strip().lower()) for h in headers]
    if "network score" not in headers or not any(h in headers for h in ("ip", "ip address")):
        return None
    score_idx = headers.index("network score")
    points_idx = next((i for i,h in enumerate(headers)
                       if h in {"uptime points earned", "points earned", "uptime points"}), None)
    status_idx = next((i for i,h in enumerate(headers)
                       if h in {"status", "connection", "connection status"}), None)
    if not rows:
        # Empty table can be loading or a rendering change; do not report zero.
        return None
    networks = []
    for row in rows:
        cells = row.get("cells", [])
        if len(cells) != len(headers):
            return None
        candidates = row.get("status_labels", [])
        if status_idx is not None:
            candidates = [*candidates, cells[status_idx]]
        known = {state_of(x) for x in candidates} - {"unknown"}
        state = next(iter(known)) if len(known) == 1 else "unknown"
        score = number(cells[score_idx])
        if score is not None and not 0 <= score <= 100:
            score = None
        networks.append({"status": state, "network_score": score,
                         "uptime_points": number(cells[points_idx]) if points_idx is not None else None})
    return networks


POINT_KEYS = {"epoch_points", "today_points", "epoch_network_points",
              "epoch_uptime_points", "today_network_points", "today_uptime_points"}
FAILURES = {"login_required", "access_blocked", "dashboard_unrecognized",
            "unexpected_page", "browser_error"}


def valid_number(value, cap=1e15):
    return type(value) in (int, float) and 0 <= value <= cap


def validate_extension_result(obj):
    """Reconstruct only the numeric/status schema; never save arbitrary text."""
    if not isinstance(obj, dict):
        raise ValueError("Invalid result")
    status = obj.get("status")
    if status in FAILURES:
        return result(status)
    if status != "partial":
        raise ValueError("Invalid status")
    points = obj.get("points")
    if not isinstance(points, dict) or any(k not in POINT_KEYS or not valid_number(v)
                                           for k, v in points.items()):
        raise ValueError("Invalid points")
    rows = obj.get("networks")
    if rows is None:
        if not points:
            raise ValueError("Empty result")
        return result("partial", visible_networks=None, connected=None, disconnected=None,
                      unknown=None, network_counts_complete=False, points=points)
    if not isinstance(rows, list) or not 1 <= len(rows) <= 500:
        raise ValueError("Invalid networks")
    networks = []
    for r in rows:
        if not isinstance(r, dict) or r.get("status") not in {"connected", "disconnected", "unknown"}:
            raise ValueError("Invalid network status")
        score, uptime = r.get("network_score"), r.get("uptime_points")
        if ((score is not None and not valid_number(score, 100)) or
                (uptime is not None and not valid_number(uptime))):
            raise ValueError("Invalid network points")
        networks.append({"status": r["status"], "network_score": score, "uptime_points": uptime})
    counts = {k: sum(n["status"] == k for n in networks)
              for k in ("connected", "disconnected", "unknown")}
    return result("partial", visible_networks=len(networks), network_counts_complete=False,
                  points=points, **counts)


def pairing_key():
    try:
        key = PAIR_FILE.read_text(encoding="ascii").strip()
        return key if re.fullmatch(r"[a-f0-9]{64}", key) else None
    except (OSError, UnicodeError):
        return None


def chrome_candidates():
    """Prefer registered/installed Chrome over PATH or Windows app aliases."""
    if os.name == "nt":
        import winreg
        key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe"
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            for view in (0, winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
                try:
                    with winreg.OpenKey(root, key, 0, winreg.KEY_READ | view) as k:
                        value = winreg.QueryValue(k, None)
                    if isinstance(value, str):
                        yield Path(os.path.expandvars(value.strip().strip('"')))
                except OSError:
                    continue
        for env in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            base = os.environ.get(env)
            if base:
                yield Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"
        # Do not search PATH on Windows: executable aliases or local files may
        # shadow the real Chrome binary and trigger an OS launch error.
    else:
        for name in ("google-chrome", "google-chrome-stable", "chromium"):
            path = shutil.which(name)
            if path:
                yield Path(path)


def valid_chrome_binary(path):
    try:
        if not path.is_absolute() or not path.is_file():
            return False
        if os.name != "nt":
            return os.access(path, os.X_OK)
        if path.name.lower() != "chrome.exe" or path.stat().st_size < 65536:
            return False
        with path.open("rb") as fp:
            if fp.read(2) != b"MZ":
                return False
            fp.seek(60)
            offset = int.from_bytes(fp.read(4), "little")
            if not 64 <= offset <= min(path.stat().st_size - 4, 1048576):
                return False
            fp.seek(offset)
            return fp.read(4) == b"PE\0\0"
    except OSError:
        return False


def wake_chrome(port, ident):
    """Open the local wake tab via the installed Chrome executable."""
    seen = set()
    for candidate in chrome_candidates():
        name = str(candidate).lower()
        if name in seen or not valid_chrome_binary(candidate):
            continue
        seen.add(name)
        try:
            subprocess.Popen([str(candidate), "--new-tab",
                              f"http://127.0.0.1:{port}/wake/{ident}"],
                             executable=str(candidate),
                             cwd=str(candidate.parent),
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except OSError:
            continue
    return False


def bridge_check(key, wait=WAIT_SECONDS, port=PORT, wake=False):
    """One authenticated job over loopback, with bounded lifetime and no CORS wildcard."""
    ident = secrets.token_hex(16)
    job = {"claimed": False, "result": None}
    started = time.monotonic()
    waking = False

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(3)

        def log_message(self, *args):
            pass

        def reply(self, code, value):
            raw = json.dumps(value, allow_nan=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            if self.headers.get("Origin") == EXTENSION_ORIGIN:
                self.send_header("Access-Control-Allow-Origin", EXTENSION_ORIGIN)
                self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Headers", "X-EVA-Grass-Key, Content-Type")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                if self.headers.get("Access-Control-Request-Private-Network") == "true":
                    self.send_header("Access-Control-Allow-Private-Network", "true")
            self.end_headers()
            self.wfile.write(raw)

        def valid_origin(self):
            return (self.headers.get("Host") == "127.0.0.1:" + str(self.server.server_port)
                    and self.headers.get("Origin") in (None, EXTENSION_ORIGIN))

        def authorized(self):
            supplied = self.headers.get("X-EVA-Grass-Key", "")
            return (self.valid_origin() and bool(re.fullmatch(r"[a-f0-9]{64}", supplied))
                    and secrets.compare_digest(supplied, key))

        def do_OPTIONS(self):
            if not self.valid_origin() or self.headers.get("Origin") != EXTENSION_ORIGIN:
                return self.reply(403, {})
            self.reply(200, {})

        def do_GET(self):
            if self.path == "/wake/" + ident:
                if not self.valid_origin():
                    return self.reply(403, {})
                # No secret or account data in this page. The extension sends
                # its authenticated claim from its own service worker.
                raw = b"<!doctype html><html><meta charset='utf-8'><title>EVA Grass check</title><p>Connecting to EVA Grass Reader. If this tab stays open, reload the extension or click Check now, then close this tab.</p></html>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
                self.end_headers()
                self.wfile.write(raw)
                return
            if not self.authorized():
                return self.reply(403, {})
            matched = self.path == "/job?wake=" + ident
            if self.path != "/job" and not matched:
                return self.reply(404, {})
            if job["claimed"]:
                return self.reply(200, {"id": None, "matched": matched})
            # Briefly prefer the direct wake over an explicit popup Check now.
            # The popup remains a manual recovery option.
            if waking and not matched and time.monotonic() - started < 4:
                return self.reply(200, {"id": None})
            job["claimed"] = True
            self.reply(200, {"id": ident})

        def do_POST(self):
            if not self.authorized():
                return self.reply(403, {})
            if self.path != "/result":
                return self.reply(404, {})
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 1 <= size <= 128000 or self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                    raise ValueError
                data = json.loads(self.rfile.read(size))
                if not isinstance(data, dict) or data.get("id") != ident or not job["claimed"] or job["result"] is not None:
                    raise ValueError
                job["result"] = validate_extension_result(data.get("result"))
                version = data.get("result", {}).get("reader_version")
                job["result"]["reader_version"] = version if isinstance(version, str) and re.fullmatch(r"\d+(?:\.\d+){1,3}", version) else "unknown"
            except (ValueError, TypeError, OverflowError, OSError):
                return self.reply(400, {})
            self.reply(200, {"ok": True})

    try:
        with HTTPServer(("127.0.0.1", port), Handler) as server:
            server.timeout = .25
            started = time.monotonic()
            waking = wake and wake_chrome(server.server_port, ident)
            if wake and not waking:
                return result("chrome_launch_failed")
            deadline = started + wait
            while time.monotonic() < deadline and job["result"] is None:
                server.handle_request()
    except OSError:
        return result("bridge_error")
    if job["result"] is not None:
        return job["result"]
    return result("browser_timeout" if job["claimed"] else "extension_unavailable")


def save_local(obj):
    DATA.mkdir(parents=True, exist_ok=True)
    tmp = CACHE.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    tmp.replace(CACHE)
    if obj["success"]:
        NOTICE.unlink(missing_ok=True)


def last_status():
    try:
        obj = json.loads(CACHE.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except (OSError, ValueError):
        return {}


def available():
    return READY.is_file()


def due():
    if not available():
        return False
    stamp = last_status().get("checked_at", 0)
    return type(stamp) in (int, float) and time.time() - stamp >= COOLDOWN


def check_status(wake=True):
    if not available():
        return result("setup_required")
    key = pairing_key()
    if not key:
        return result("setup_required")
    if not LOCK.acquire(blocking=False):
        return result("busy")
    try:
        obj = bridge_check(key, wake=wake)
        try:
            save_local(obj)
        except OSError:
            pass
        return obj
    finally:
        LOCK.release()


def setup():
    print("Use only if permitted by Grass. No Google password or token is needed.")
    PAIR_FILE.parent.mkdir(parents=True, exist_ok=True)
    key = pairing_key()
    if not key:
        key = secrets.token_hex(32)
        PAIR_FILE.write_text(key, encoding="ascii")
    print("\n1. Open chrome://extensions in your normal Chrome profile.")
    print("2. Enable Developer mode, click Load unpacked, and select:")
    print(str(ROOT / "grass_extension"))
    print("3. Open the EVA Grass Reader extension from the Extensions menu.")
    print("4. Paste this LOCAL pairing code into the extension popup and click Save pairing:")
    print(key)
    print("   Do not share this code or paste it into chat.")
    print("5. Make sure https://app.grass.io/dashboard is logged in normally.")
    input("Press Enter here when paired (keep Chrome running). ")
    print("Testing Chrome connection; use Check now in the extension to test immediately.")
    obj = bridge_check(key, wake=True)
    if obj["status"] not in {"extension_unavailable", "browser_timeout", "bridge_error", "chrome_launch_failed"}:
        READY.touch()
        save_local(obj)
        print("Chrome extension connected. EVA Grass checks enabled.")
    print(json.dumps(compact_result(obj), ensure_ascii=False))
    return 0 if obj["success"] else 1


def wants_check(message):
    return bool(re.search(r"\bgrass\b", message, re.I) and
                re.search(r"检查|查看|看看|看下|多少|在线|离线|积分|分数|设备|状态|运行|check|status|points|score|online|offline|devices|how many", message, re.I))


def compact_result(obj):
    """Minimal standalone skill output; internal timestamps remain in local cache."""
    if not obj.get("success"):
        return {"status": obj.get("status")}
    points = obj.get("points", {})
    known = obj.get("unknown") == 0 and obj.get("visible_networks") is not None
    return {"status": obj.get("status"),
            "connected": obj.get("connected") if known else None,
            "epoch_network_points": points.get("epoch_network_points"),
            "epoch_uptime_points": points.get("epoch_uptime_points")}


def format_result(obj):
    status = obj.get("status")
    if obj.get("success"):
        lines = ["主人，Grass 本次检查结果："]
        n = obj.get("visible_networks")
        connected = obj.get("connected")
        unknown = obj.get("unknown")
        if n is None:
            lines.append("网络数量：暂时无法读取")
        elif unknown == 0 and connected is not None:
            lines.append(f"在线网络：{connected} 个（可见网络共 {n} 个）")
        else:
            lines.append(f"可见网络：{n} 个（在线数量尚未确认）")
        points = obj.get("points", {})
        # Prefer the explicit epoch network points displayed on the dashboard.
        for key, label in (("epoch_network_points", "Epoch Network Points"),
                           ("epoch_points", "Epoch 积分"),
                           ("today_points", "今日积分"),
                           ("today_network_points", "今日 Network Points")):
            if key in points:
                lines.append(f"{label}：{points[key]:,}")
                break
        else:
            lines.append("积分：暂时无法读取")
        return "\n".join(lines)
    errors = {"setup_required":"Grass 还没有配置，请运行 SETUP_GRASS.bat 安装并配对 Chrome 扩展。",
              "login_required":"Grass 登录已失效或需要重新登录，请在你平时使用的 Chrome 打开 Grass 官方网页重新登录。",
              "access_blocked":"Grass 网站要求验证或限制访问，请手动检查，我不会绕过。",
              "dashboard_unrecognized":"Grass 网页结构暂时无法识别，不能确定网络状态。",
              "unexpected_page":"Grass 页面跳转异常，无法确认账户状态。",
              "browser_error":"Grass 网页检查失败，请确认 Chrome 和网络正常。",
              "extension_unavailable":"没有收到 Chrome 扩展回应，请确认 Chrome 已开启、扩展已启用且配对正确。",
              "chrome_launch_failed":"无法启动已安装的 Chrome，请确认正常 Chrome 可以打开。可运行 grass.py --no-wake 后点击扩展的 Check now 测试。",
              "browser_timeout":"Chrome 扩展已接收请求，但读取网页超时，请稍后再试。",
              "bridge_error":"Grass 本地连接无法启动，请确认端口 8766 未被其他程序占用。",
              "dependency_missing":"Grass 工具依赖缺失，请重新运行登录配置。",
              "busy":"Grass 检查正在运行，请稍后再试。"}
    return "主人，" + errors.get(status, "Grass 检查失败，目前无法确定状态。")


def needs_login_notice(obj):
    return obj.get("status") == "login_required" and not NOTICE.exists()


def mark_login_notified():
    DATA.mkdir(parents=True, exist_ok=True)
    NOTICE.touch()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--setup", "--login", dest="setup", action="store_true", help="Pair the Chrome extension (old --login command is an alias)")
    parser.add_argument("--disable", action="store_true", help="Disable EVA checks without deleting the Chrome session")
    parser.add_argument("--no-wake", action="store_true", help="Do not launch Chrome; click Check now in the existing extension popup")
    args = parser.parse_args()
    if args.disable:
        READY.unlink(missing_ok=True)
        return 0
    if args.setup or (not available() and sys.stdin.isatty()):
        try:
            return setup()
        except Exception:
            print("Grass setup failed. Check local extension pairing and connection.", file=sys.stderr)
            return 1
    obj = check_status(wake=not args.no_wake)
    if obj.get("success") and obj.get("reader_version") in (None, "unknown", "1.0.0", "1.1.0", "1.2.0"):
        print("Reload EVA Grass Reader 1.2.1 in chrome://extensions to use the new parser.", file=sys.stderr)
    print(json.dumps(compact_result(obj), ensure_ascii=False))
    return 0 if obj["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
