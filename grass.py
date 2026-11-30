"""Read-only Grass dashboard check. Run python grass.py --login once.

The browser profile and last result are local only. No private API, token
extraction, CAPTCHA bypass, account changes or arbitrary model-supplied URLs.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
PROFILE = ROOT / "secrets" / "grass_browser"
DATA = Path(os.environ.get("EVA_DATA_DIR", ROOT / "data")) / "grass"
READY = PROFILE / ".eva-enabled"
CACHE = DATA / "last_status.json"
NOTICE = DATA / "login_notice"
URL = "https://app.grass.io/dashboard"
HOSTS = {"app.grass.io", "app.getgrass.io"}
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


def allowed_page(page):
    u = urlsplit(page.url)
    return u.scheme == "https" and u.hostname in HOSTS and u.port in (None, 443)


def login_screen(page):
    if not allowed_page(page):
        return False
    path = urlsplit(page.url).path.lower()
    return bool(re.search(r"/(?:login|sign-in|signin)(?:/|$)", path)
                or page.locator('input[type="password"]:visible').count())


def read_dashboard(page):
    if not allowed_page(page):
        return result("unexpected_page")
    if login_screen(page):
        return result("login_required")
    text = page.locator("body").inner_text(timeout=5000)
    if re.search(r"verify you are human|captcha|checking your browser|access denied|too many requests", text, re.I):
        return result("access_blocked")
    if not re.search(r"\byour networks\b", text, re.I):
        return result("dashboard_unrecognized")
    points = points_from_text(text)
    networks = None
    for table in page.locator('table,[role="table"],[role="grid"]').all()[:20]:
        if not table.is_visible():
            continue
        headers = table.locator('thead th,[role="columnheader"]').all_inner_texts()
        rows = []
        for row in table.locator('tbody tr,[role="row"]').all()[:500]:
            if not row.is_visible():
                continue
            cells = row.locator('td,[role="cell"],[role="gridcell"]').all_inner_texts()
            if not cells:
                continue
            # Extract only explicit status attributes, not colors or CSS class guesses.
            labels = row.locator('[aria-label],[title],[data-state]').evaluate_all(
                "(nodes) => nodes.flatMap(n => ['aria-label','title','data-state'].map(a => n.getAttribute(a)).filter(Boolean))")
            rows.append({"cells": cells, "status_labels": labels})
        parsed = parse_table(headers, rows)
        if parsed is not None:
            if networks is not None:
                return result("dashboard_unrecognized")
            networks = parsed
    if networks is None and not points:
        return result("dashboard_unrecognized")
    if networks is None:
        return result("partial", visible_networks=None, connected=None, disconnected=None,
                      unknown=None, network_counts_complete=False, points=points)
    counts = {k: sum(n["status"] == k for n in networks)
              for k in ("connected", "disconnected", "unknown")}
    # The authenticated DOM has not been verified; visible rows are not an account-wide count.
    # Do not promise pagination completeness or physical device counts.
    return result("partial", visible_networks=len(networks), network_counts_complete=False,
                  networks=networks, points=points, **counts)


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


def check_status():
    if not available():
        return result("setup_required")
    if not LOCK.acquire(blocking=False):
        return result("busy")
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(str(PROFILE), headless=True,
                                                       timeout=15000)
            try:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                response = page.goto(URL, wait_until="domcontentloaded", timeout=25000)
                if response and response.status in (403, 429):
                    obj = result("access_blocked")
                elif response and response.status == 401:
                    obj = result("login_required")
                else:
                    # Poll only the already-rendered page, never repeatedly reload it.
                    obj = result("dashboard_unrecognized")
                    for _ in range(8):
                        obj = read_dashboard(page)
                        if obj["status"] not in {"dashboard_unrecognized", "unexpected_page"}:
                            break
                        page.wait_for_timeout(1000)
            finally:
                ctx.close()
    except ImportError:
        obj = result("dependency_missing")
    except Exception:
        obj = result("browser_error")
    finally:
        try:
            if "obj" in locals():
                save_local(obj)
        except OSError:
            pass
        LOCK.release()
    return obj


def login():
    print("Use this read-only tool only if permitted by Grass. "
          "Complete login yourself; do not paste passwords into EVA.")
    if input("Continue with local browser setup? [y/N] ").strip().lower() != "y":
        return 1
    PROFILE.mkdir(parents=True, exist_ok=True)
    subprocess.check_call([sys.executable, "-m", "pip", "install", "playwright>=1.48,<2"])
    subprocess.check_call([sys.executable, "-m", "playwright", "install", "chromium"])
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(str(PROFILE), headless=False, timeout=30000)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(URL, wait_until="domcontentloaded", timeout=30000)
            input("Log in manually, open Dashboard, then press Enter here (leave browser open). ")
            obj = read_dashboard(page)
            if not obj["success"]:
                print(json.dumps(obj, ensure_ascii=False))
                return 1
            READY.touch()
            save_local(obj)
            print(json.dumps(obj, ensure_ascii=False))
            return 0
        finally:
            ctx.close()


def wants_check(message):
    return bool(re.search(r"\bgrass\b", message, re.I) and
                re.search(r"检查|查看|看看|看下|多少|在线|离线|积分|分数|设备|状态|运行|check|status|points|score|online|offline|devices|how many", message, re.I))


def format_result(obj):
    status = obj.get("status")
    if obj.get("success"):
        lines = ["主人，Grass 本次检查结果："]
        n = obj.get("visible_networks")
        if n is not None:
            lines.append(f"网页可见网络：{n} 个，在线 {obj['connected']}，离线 {obj['disconnected']}，未知 {obj['unknown']}。")
            lines.append("这些是当前可见网络，不保证包含全部网络，也不等于物理设备数。")
            scores = [str(r["network_score"])+"%" if r["network_score"] is not None else "未知"
                      for r in obj.get("networks", [])]
            if scores:
                lines.append("Network Score：" + "、".join(scores[:30]))
        else:
            lines.append("网络列表暂时无法识别。")
        labels = {"epoch_points":"本 Epoch 积分", "today_points":"今日积分",
                  "epoch_network_points":"本 Epoch Network Points", "epoch_uptime_points":"本 Epoch Uptime Points",
                  "today_network_points":"今日 Network Points", "today_uptime_points":"今日 Uptime Points"}
        for k, label in labels.items():
            if k in obj.get("points", {}):
                lines.append(f"{label}：{obj['points'][k]:,}")
        if not obj.get("points"):
            lines.append("积分暂时无法识别。")
        return "\n".join(lines)
    errors = {"setup_required":"Grass 还没有配置，请先运行 python grass.py --login。",
              "login_required":"Grass 登录已失效或需要重新登录，请运行 python grass.py --login。",
              "access_blocked":"Grass 网站要求验证或限制访问，请手动检查，我不会绕过。",
              "dashboard_unrecognized":"Grass 网页结构暂时无法识别，不能确定网络状态。",
              "unexpected_page":"Grass 页面跳转异常，无法确认账户状态。",
              "browser_error":"Grass 浏览器检查失败，请确认网络和浏览器没有被占用。",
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
    parser.add_argument("--login", action="store_true", help="Set up or renew the local session")
    parser.add_argument("--disable", action="store_true", help="Disable EVA access without deleting the profile")
    args = parser.parse_args()
    if args.disable:
        READY.unlink(missing_ok=True)
        return 0
    if args.login or (not available() and sys.stdin.isatty()):
        try:
            return login()
        except Exception:
            print("Grass setup failed. Check browser installation and connection.", file=sys.stderr)
            return 1
    obj = check_status()
    print(json.dumps(obj, ensure_ascii=False))
    return 0 if obj["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
