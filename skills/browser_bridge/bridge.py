"""Shared authenticated Chrome Native Messaging transport.
Keep the existing host ID, extension ID, pairing file and named pipe for upgrades.
Only bounded declarative read requests are permitted; never execute supplied scripts.
"""
import hashlib
import hmac
import json
import os
from pathlib import Path
from multiprocessing.connection import Client, Listener
import queue
import re
import secrets
import struct
import sys
import threading
import time
from skills.browser_bridge.protocol import validate_spec, validate_response

ROOT = Path(__file__).resolve().parents[2]
PAIR_FILE = ROOT / "secrets" / "grass_pairing.key"
HOST_NAME = "com.eva.grass_reader"
EXTENSION_ORIGIN = "chrome-extension://ghoojldgmffikmckceipmhjcdfmnakco"
WAIT_SECONDS = 35
PROTOCOL_VERSION = 4
EXTENSION_VERSION = "3.1.0"
LOCK = threading.Lock()

def result(status, **extra):
    return {"status": status, "success": status in {"ok", "partial"},
            "checked_at": int(time.time()), **extra}

def pairing_key():
    try:
        key = PAIR_FILE.read_text(encoding="ascii").strip()
        return key if re.fullmatch(r"[a-f0-9]{64}", key) else None
    except (OSError, UnicodeError):
        return None


def pipe_address(key):
    return r"\\.\pipe\EVA-Grass-" + hashlib.sha256(key.encode("ascii")).hexdigest()[:32]


def native_read(stream):
    header = stream.read(4)
    if not header:
        raise EOFError
    if len(header) != 4:
        raise ValueError("Incomplete header")
    size = struct.unpack("<I", header)[0]
    if not 1 <= size <= 128000:
        raise ValueError("Invalid message size")
    data = stream.read(size)
    if len(data) != size:
        raise EOFError
    obj = json.loads(data)
    if not isinstance(obj, dict):
        raise ValueError("Invalid message")
    return obj


def native_write(stream, obj):
    raw = json.dumps(obj, ensure_ascii=False, allow_nan=False).encode("utf-8")
    if not 1 <= len(raw) <= 128000:
        raise ValueError("Invalid message size")
    stream.write(struct.pack("<I", len(raw)) + raw)
    stream.flush()


def register_native_host():
    if os.name != "nt":
        raise OSError("Windows only")
    import winreg
    # Preserve existing Windows registration and extension pairing.
    launcher = Path(__file__).with_name("native_host.bat")
    if not launcher.is_file():
        raise OSError("Native host launcher missing")
    dest = ROOT / "secrets" / "grass_native_host.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps({
        "name": HOST_NAME,
        "description": "EVA shared read-only browser bridge",
        "path": str(launcher),
        "type": "stdio",
        "allowed_origins": [EXTENSION_ORIGIN + "/"],
    }, indent=2), encoding="utf-8")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER,
                          r"Software\Google\Chrome\NativeMessagingHosts" + "\\" + HOST_NAME) as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, str(dest))


def native_host(origin):
    """Chrome starts this authenticated host. Wait for local pipe requests;
    never poll a website, execute arbitrary instructions, or unpickle data.
    """
    if os.name != "nt" or origin.rstrip("/") != EXTENSION_ORIGIN:
        return 1
    import msvcrt
    msvcrt.setmode(sys.stdin.fileno(), os.O_BINARY)
    msvcrt.setmode(sys.stdout.fileno(), os.O_BINARY)
    source, sink = sys.stdin.buffer, sys.stdout.buffer
    key = pairing_key()
    if not key:
        return 1
    try:
        hello = native_read(source)
        supplied = hello.get("key")
        if (hello.get("type") != "hello" or not isinstance(supplied, str)
                or not hmac.compare_digest(key, supplied)):
            return 1
        listener = Listener(pipe_address(key), family="AF_PIPE",
                            authkey=bytes.fromhex(key))
    except (OSError, EOFError, ValueError):
        return 1
    compatible = (hello.get("protocol") == PROTOCOL_VERSION and
                  hello.get("version") == EXTENSION_VERSION)
    messages = queue.Queue(maxsize=8)

    def receive_browser():
        try:
            while True:
                messages.put(native_read(source), timeout=1)
        except (EOFError, OSError, ValueError, queue.Full):
            # Browser disconnected, including while blocked in accept().
            os._exit(0)

    threading.Thread(target=receive_browser, daemon=True).start()
    try:
        native_write(sink, {"type": "ready", "protocol": PROTOCOL_VERSION})
        while True:
            try:
                conn = listener.accept()
            except Exception:
                continue
            with conn:
                try:
                    if not conn.poll(3):
                        continue
                    req = json.loads(conn.recv_bytes(32000))
                    if req == {"action": "ping"}:
                        diagnostic = {"status":"protocol_mismatch","protocol":PROTOCOL_VERSION}
                        if compatible:
                            ident = secrets.token_hex(16)
                            native_write(sink, {"type":"ping","id":ident})
                            diagnostic = {"status":"extension_no_reply","protocol":PROTOCOL_VERSION}
                            until = time.monotonic() + 2
                            while time.monotonic() < until:
                                try:
                                    msg = messages.get(timeout=max(0.01, until-time.monotonic()))
                                except queue.Empty:
                                    break
                                if (msg.get("type") == "pong" and msg.get("id") == ident
                                        and msg.get("protocol") == PROTOCOL_VERSION
                                        and msg.get("version") == EXTENSION_VERSION):
                                    diagnostic = {"status":"ready","protocol":PROTOCOL_VERSION,
                                                  "extension_version":EXTENSION_VERSION}
                                    break
                        conn.send_bytes(json.dumps(diagnostic).encode("utf-8"))
                        continue
                    if not compatible:
                        conn.send_bytes(b'{"status":"protocol_mismatch"}')
                        continue
                    if not isinstance(req, dict) or set(req) != {"action","spec"} or req["action"] != "read":
                        conn.send_bytes(b'{"status":"bridge_error"}')
                        continue
                    try:
                        spec = validate_spec(req["spec"])
                    except (ValueError, TypeError):
                        conn.send_bytes(b'{"status":"invalid_rule"}')
                        continue
                    ident = secrets.token_hex(16)
                    native_write(sink, {"type": "read", "id": ident, "spec": spec})
                    deadline = time.monotonic() + 28
                    ack_deadline = time.monotonic() + 5
                    acknowledged = False
                    obj = result("extension_no_reply")
                    while time.monotonic() < (deadline if acknowledged else ack_deadline):
                        try:
                            until = deadline if acknowledged else ack_deadline
                            msg = messages.get(timeout=max(0.01, until-time.monotonic()))
                        except queue.Empty:
                            break
                        if msg.get("id") != ident:
                            continue
                        if msg.get("type") == "ack":
                            acknowledged = True
                            obj = result("browser_timeout")
                            continue
                        if msg.get("type") != "result":
                            continue
                        try:
                            obj = validate_response(spec, msg.get("result"))
                        except (ValueError, TypeError):
                            obj = result("dashboard_unrecognized")
                        break
                    conn.send_bytes(json.dumps(obj, allow_nan=False).encode("utf-8"))
                except (OSError, EOFError, ValueError, TypeError):
                    continue
    except (OSError, EOFError):
        return 1
    finally:
        listener.close()


def bridge_check(key, wait=WAIT_SECONDS, action="read", spec=None):
    """One authenticated local named-pipe request. No TCP/HTTP listener."""
    if action not in {"ping", "read"}:
        return result("bridge_error")
    try:
        packet = {"action":action} if action == "ping" else {"action":"read","spec":validate_spec(spec)}
    except (ValueError, TypeError):
        return result("invalid_rule")
    if os.name != "nt":
        return result("unsupported_platform")
    try:
        if action == "read":
            health = bridge_check(key, wait=5, action="ping")
            if health.get("status") != "ready":
                return result(health.get("status", "bridge_error"))
        with Client(pipe_address(key), family="AF_PIPE",
                    authkey=bytes.fromhex(key)) as conn:
            conn.send_bytes(json.dumps(packet, ensure_ascii=False).encode("utf-8"))
            if not conn.poll(wait):
                return result("browser_timeout")
            obj = json.loads(conn.recv_bytes(128000))
            if not isinstance(obj, dict) or not isinstance(obj.get("status"), str):
                return result("bridge_error")
            if action == "ping":
                if obj.get("status") == "ready" and (obj.get("protocol") != PROTOCOL_VERSION
                        or obj.get("extension_version") != EXTENSION_VERSION):
                    return {"status":"protocol_mismatch","protocol":PROTOCOL_VERSION}
                return obj
            return validate_response(packet["spec"], obj)
    except (OSError, EOFError, ValueError, TypeError):
        return result("extension_unavailable")
    except Exception:
        return result("bridge_error")



def request(spec):
    try:
        spec = validate_spec(spec)
    except (ValueError, TypeError):
        return result("invalid_rule")
    key = pairing_key()
    if not key:
        return result("setup_required")
    if not LOCK.acquire(blocking=False):
        return result("busy")
    try:
        return bridge_check(key, spec=spec)
    finally:
        LOCK.release()

if __name__ == "__main__":
    sys.exit(native_host(sys.argv[1]) if len(sys.argv) >= 2 else 1)
