"""Register the public extension; reuse the existing local pairing key."""
import secrets
from pathlib import Path
from skills.browser_bridge import bridge

def main():
    key=bridge.pairing_key()
    if not key:
        bridge.PAIR_FILE.parent.mkdir(parents=True,exist_ok=True)
        key=secrets.token_hex(32)
        bridge.PAIR_FILE.write_text(key,encoding="ascii")
    bridge.register_native_host()
    print("Chrome: remove the old EVA Browser Bridge, then Load unpacked from:")
    print(Path(__file__).with_name("extension"))
    print("Pairing code (local only; do not share):")
    print(key)
    print("In the extension, Save & connect, then authorize each needed website origin.")
    input("Press Enter after it shows Connected. ")
    diagnostic = bridge.bridge_check(key,wait=5,action="ping")
    print("Connection test:", diagnostic)
    return 0 if diagnostic.get("status")=="ready" else 1

if __name__=="__main__":
    raise SystemExit(main())
