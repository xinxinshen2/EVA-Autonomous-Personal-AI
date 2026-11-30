"""Windows first-run setup: install Ollama if missing, start it, pull missing models."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from urllib.request import build_opener, ProxyHandler

API = "http://127.0.0.1:11434"
HTTP = build_opener(ProxyHandler({}))


def request(path):
    with HTTP.open(API + path, timeout=4) as response:
        return json.load(response)


def locate():
    candidates = [shutil.which("ollama.exe"),
                  str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"),
                  str(Path(os.environ.get("ProgramFiles", "")) / "Ollama" / "ollama.exe")]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    return None


def ready():
    try:
        return bool(request("/api/version").get("version"))
    except (OSError, ValueError, AttributeError):
        return False


def ensure_cli():
    cli = locate()
    if cli:
        return cli
    winget = shutil.which("winget.exe")
    if not winget:
        raise RuntimeError("Windows Package Manager (winget) is unavailable. Install Ollama from https://ollama.com/download/windows, then start EVA again.")
    print("[Ollama] Installing the official Ollama package via Windows Package Manager.", flush=True)
    subprocess.run([winget, "install", "--id", "Ollama.Ollama", "--exact", "--source", "winget",
                    "--accept-package-agreements", "--accept-source-agreements", "--silent"],
                   check=True)
    for _ in range(30):
        cli = locate()
        if cli:
            return cli
        time.sleep(1)
    raise RuntimeError("Ollama installation completed but its executable was not found. Restart the launcher or check the installation.")


def ensure_server(cli, env, log):
    if ready():
        return
    print("[Ollama] Starting local inference server...", flush=True)
    with log.open("ab") as output:
        process = subprocess.Popen([cli, "serve"], env=env, stdout=output, stderr=subprocess.STDOUT,
                                   stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    for _ in range(60):
        if ready():
            return
        if process.poll() is not None:
            # The tray app may have started its own server concurrently.
            time.sleep(2)
            if ready():
                return
            raise RuntimeError("Ollama server exited. See " + str(log))
        time.sleep(1)
    raise RuntimeError("Ollama did not become ready. See " + str(log))


def ensure_models(cli, env, models):
    installed = {item.get("name") or item.get("model") for item in request("/api/tags").get("models", [])}
    for model in dict.fromkeys(models):
        if not model:
            continue
        normalized = model if ":" in model.rsplit("/", 1)[-1] else model + ":latest"
        if model in installed or normalized in installed:
            print("[Model] Already installed: " + model, flush=True)
            continue
        print("[Model] Downloading: " + model + " (first run only; may be several GB)", flush=True)
        subprocess.run([cli, "pull", model], check=True, env=env)
        installed.add(normalized)


def main():
    from core import eva
    s = eva.settings()
    env = os.environ.copy()
    env["OLLAMA_HOST"] = "127.0.0.1:11434"
    eva.DATA.mkdir(parents=True, exist_ok=True)
    cli = ensure_cli()
    ensure_server(cli, env, eva.DATA / "ollama-server.log")
    ensure_models(cli, env, [s["model"], s["embedding"]])
    print("[EVA] Local AI runtime and models ready.", flush=True)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        print("[Setup failed] " + str(exc), file=sys.stderr, flush=True)
        sys.exit(1)
