"""Preserve old ignored overlay files before a fast-forward restoring public skills.

Run from the EVA root after fetching the incoming public commit.
"""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path.cwd()
PATHS = ["skills/browser_bridge/__init__.py","skills/browser_bridge/bridge.py","skills/browser_bridge/native_host.bat","skills/router.py","skills/__init__.py","skills/gemini/SETUP_GEMINI.bat","skills/gemini/SET_GEMINI_LIMITS.bat","skills/gemini/__init__.py","skills/gemini/gemini.py","skills/weather/__init__.py","skills/weather/weather.py","tests/test_gemini.py","tests/test_weather.py"]
def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)

def main():
    if Path(git("rev-parse", "--show-toplevel").decode().strip()).resolve() != ROOT.resolve():
        raise RuntimeError("Run from the EVA repository root.")
    manifest = ROOT / ".eva-private-skills-manifest.json"
    if manifest.is_symlink():
        raise RuntimeError("Unsafe manifest path.")
    old = json.loads(manifest.read_text(encoding="utf-8")) if manifest.exists() else {}
    tracked = set(git("ls-files").decode().splitlines())
    incoming = set(git("ls-tree", "-r", "--name-only", "FETCH_HEAD").decode().splitlines())
    moves = []
    for name in PATHS:
        p = ROOT / name
        if name in tracked or name not in incoming or not p.exists():
            continue
        if p.is_symlink() or not p.is_file() or not p.resolve().is_relative_to(ROOT.resolve()):
            raise RuntimeError("Unsafe path: " + name)
        current = p.read_bytes()
        remote = git("show", "FETCH_HEAD:" + name)
        if (hashlib.sha256(current).hexdigest() != old.get(name)
                and current.replace(b"\r\n", b"\n") != remote.replace(b"\r\n", b"\n")):
            raise RuntimeError("Local file differs from installed or incoming version; back it up manually: " + name)
        moves.append((name, p))
    if moves:
        backup = Path(tempfile.mkdtemp(prefix="eva-public-skill-backup-"))
        for name,p in moves:
            dest = backup / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(p), str(dest))
        print("Previous overlay files preserved in:", backup)
    else:
        print("No old overlay conflicts.")

if __name__ == "__main__":
    main()
