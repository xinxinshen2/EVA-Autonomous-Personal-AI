"""Install the owner's private skill package without exposing credentials or memories."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
CHECKOUT = ROOT / ".eva-private-skills"
MANIFEST = ROOT / ".eva-private-skills-manifest.json"
REMOTE = "https://github.com/xinxinshen2/EVA-Private-Skills.git"
TESTS = {"tests/test_grass.py", "tests/test_skill_router.py", "tests/test_alas.py", "tests/test_browser_bridge.py"}
REQUIRED = {"skills/grass/grass.py"}
PUBLIC_PATHS = ["skills/browser_bridge/__init__.py","skills/browser_bridge/bridge.py","skills/browser_bridge/native_host.bat","skills/router.py","skills/__init__.py","skills/gemini/SETUP_GEMINI.bat","skills/gemini/SET_GEMINI_LIMITS.bat","skills/gemini/__init__.py","skills/gemini/gemini.py","skills/weather/__init__.py","skills/weather/weather.py","tests/test_gemini.py","tests/test_weather.py"]

def git(*args, cwd=ROOT):
    return subprocess.check_output(["git", *args], cwd=cwd)

def digest(data):
    return hashlib.sha256(data).hexdigest()

def allowed(name):
    p = PurePosixPath(name)
    return (not p.is_absolute() and all(re.fullmatch(r"[A-Za-z0-9_.-]+", v)
            and v not in (".", "..") and not v.startswith(".") for v in p.parts)
            and (((name.startswith(("skills/grass/", "skills/alas/")) )
                  and p.suffix.lower() in {".py", ".bat", ".json", ".js", ".html", ".md", ".css"})
                 or name in TESTS))

def target(name):
    if not allowed(name):
        raise ValueError("Unexpected skill path: " + name)
    p = ROOT / name
    if not p.resolve().is_relative_to(ROOT) or p.is_symlink() or any(q.is_symlink() for q in p.parents if q != ROOT):
        raise ValueError("Unsafe local skill path: " + name)
    return p

def sync():
    tracked = set(git("ls-files", "--", "skills", "tests").decode().splitlines())
    if not set(PUBLIC_PATHS) <= tracked or any(allowed(n) for n in tracked):
        raise RuntimeError("Update the public EVA repository before installing private skills.")
    if CHECKOUT.is_symlink() or MANIFEST.is_symlink():
        raise RuntimeError("Unsafe private checkout or manifest path.")
    if not CHECKOUT.exists():
        subprocess.run(["git", "clone", "--branch", "main", "--single-branch", REMOTE,
                        str(CHECKOUT)], cwd=ROOT, check=True)
    else:
        if not (CHECKOUT / ".git").is_dir() or git("remote", "get-url", "origin", cwd=CHECKOUT).decode().strip() != REMOTE:
            raise RuntimeError("Private checkout is not the expected repository.")
        if git("status", "--porcelain", cwd=CHECKOUT).strip():
            raise RuntimeError("Private checkout has local changes; update stopped.")
        git("fetch", "origin", "main", cwd=CHECKOUT)
        git("merge", "--ff-only", "FETCH_HEAD", cwd=CHECKOUT)
    revision = git("rev-parse", "HEAD", cwd=CHECKOUT).decode().strip()
    old = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else {}
    if not isinstance(old, dict) or any((not allowed(n) and n not in PUBLIC_PATHS) or not isinstance(h,str) or not re.fullmatch(r"[a-f0-9]{64}",h) for n,h in old.items()):
        raise RuntimeError("Invalid local private skill manifest.")
    # Formerly private files are now tracked by the public checkout; never delete or overwrite them.
    old = {n:h for n,h in old.items() if n not in PUBLIC_PATHS}
    incoming = {}
    for record in git("ls-tree", "-r", "-z", revision, "--", "skills", "tests", cwd=CHECKOUT).split(b"\0"):
        if not record:
            continue
        meta, raw_name = record.split(b"\t", 1)
        name = raw_name.decode("utf-8")
        if name in PUBLIC_PATHS:
            continue  # compatible with the previous private package during transition
        if not allowed(name) or not meta.startswith((b"100644 blob ", b"100755 blob ")):
            raise RuntimeError("Unexpected file in private skill package: " + name)
        incoming[name] = git("show", revision + ":" + name, cwd=CHECKOUT)
    if not REQUIRED <= incoming.keys():
        raise RuntimeError("Private skill package is incomplete.")
    # Preflight all paths before changing any local file. Do not overwrite user edits.
    for name in old.keys() | incoming.keys():
        p = target(name)
        if p.exists():
            current = digest(p.read_bytes())
            if current != old.get(name) and (name not in incoming or current != digest(incoming[name])):
                raise RuntimeError("Local skill file was modified; back it up first: " + name)
    for name, data in incoming.items():
        p = target(name)
        p.parent.mkdir(parents=True, exist_ok=True)
        temp = p.with_name(p.name + ".eva-install-tmp")
        if temp.exists() or temp.is_symlink():
            raise RuntimeError("Temporary file already exists: " + str(temp))
        with temp.open("xb") as f:
            f.write(data)
        os.replace(temp, p)
    for name in old.keys() - incoming.keys():
        target(name).unlink(missing_ok=True)
    MANIFEST.write_text(json.dumps({n:digest(v) for n,v in incoming.items()}, indent=2), encoding="utf-8")
    (ROOT / "secrets").mkdir(exist_ok=True)
    (ROOT / "secrets" / "private_skills_enabled").touch()
    print("Private skills installed at " + revision[:12] + ".")
    print("Local secrets and memories were not changed.")

if __name__ == "__main__":
    try:
        sync()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        print("Private skill setup failed: " + str(exc), file=sys.stderr)
        print("Sign in to GitHub using your authorized Git client if requested, then retry.", file=sys.stderr)
        sys.exit(1)
