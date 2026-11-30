"""Local console diagnostics. Never feed these logs into prompts or memory."""
import os
import re
import sys
import threading

COLORS = {"THINKING": "38;2;240;210;255", "DECISION": "96", "SKILL": "93",
          "RESULT": "92", "WARNING": "38;2;255;181;85", "RETRY": "38;2;255;181;85",
          "ERROR": "91", "LIFE": "94", "MODEL": "94", "EVA": "38;2;240;210;255", "GEMINI": "96", "MEMORY": "92"}
RESET = "\x1b[0m"
_LOCK = threading.RLock()
# Remove terminal control characters from untrusted model/provider text.
_CONTROL = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f]")
_VT_STREAM = None
_VT_OK = False


def supports_color(stream):
    global _VT_STREAM, _VT_OK
    if "NO_COLOR" in os.environ or not getattr(stream, "isatty", lambda: False)():
        return False
    if os.name != "nt":
        return True
    if _VT_STREAM is stream:
        return _VT_OK
    # Windows Console / Windows Terminal: enable ANSI virtual-terminal output.
    _VT_STREAM, _VT_OK = stream, False
    try:
        import ctypes
        from ctypes import wintypes
        import msvcrt
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        handle = wintypes.HANDLE(msvcrt.get_osfhandle(stream.fileno()))
        mode = wintypes.DWORD()
        if kernel.GetConsoleMode(handle, ctypes.byref(mode)):
            _VT_OK = bool(kernel.SetConsoleMode(handle, mode.value | 0x0004))
    except (OSError, AttributeError, ValueError, ImportError):
        pass
    return _VT_OK


def log(kind, message):
    text = _CONTROL.sub("", str(message))
    with _LOCK:
        stream = sys.stdout
        color = COLORS.get(kind)
        use_color = bool(color and supports_color(stream))
        for line in text.splitlines() or [""]:
            line = f"[{kind}] {line}"
            if use_color:
                line = f"\x1b[{color}m{line}{RESET}"
            try:
                print(line, file=stream, flush=True)
            except UnicodeEncodeError:
                encoding = getattr(stream, "encoding", None) or "ascii"
                print(line.encode(encoding, errors="replace").decode(encoding),
                      file=stream, flush=True)


def log_generation_end(event, request, label):
    """Log only allowlisted completion metadata; never the response body."""
    event = event if isinstance(event, dict) else {}
    raw_reason = event.get("done_reason")
    reason = raw_reason if raw_reason in ("stop", "length", "load", "unload") else "unknown"
    count = event.get("eval_count")
    budget = request.get("options", {}).get("num_predict")
    count_text = str(count) if type(count) is int and count >= 0 else "unknown"
    budget_text = str(budget) if type(budget) is int else "unknown"
    context = request.get("options", {}).get("num_ctx")
    prompt = event.get("prompt_eval_count")
    context_text = str(context) if type(context) is int and context > 0 else "unknown"
    prompt_text = str(prompt) if type(prompt) is int and prompt >= 0 else "unknown"
    detail = ("; generation limit reported by Ollama" if reason == "length" else "")
    log("MODEL", f"{label}: done_reason={reason}; generated_tokens={count_text}; "
        f"num_predict={budget_text}; num_ctx={context_text}; prompt_tokens={prompt_text}{detail}")


class ThinkingLog:
    """Display only Ollama's actual message.thinking, independently of content.

    Stream bounded lines, flush partial text on completion/cancellation, and
    never construct artificial thoughts when the provider returns none.
    """
    def __init__(self, enabled, label="model"):
        self.enabled = enabled
        self.label = label
        self.pending = ""
        self.received = False

    def __enter__(self):
        return self

    def feed(self, message):
        if not self.enabled or not isinstance(message, dict):
            return
        chunk = message.get("thinking")
        if not isinstance(chunk, str) or not chunk:
            return
        self.received = True
        self.pending += _CONTROL.sub("", chunk)
        while "\n" in self.pending or len(self.pending) >= 160:
            end = self.pending.find("\n", 0, 160)
            if end >= 0:
                line, self.pending = self.pending[:end], self.pending[end+1:]
            else:
                line, self.pending = self.pending[:160], self.pending[160:]
            if line.strip():
                log("THINKING", f"{self.label}: {line}")

    def __exit__(self, exc_type, exc, tb):
        if not self.enabled:
            return False
        if self.pending.strip():
            log("THINKING", f"{self.label}: {self.pending}")
        self.pending = ""
        if exc_type is not None:
            log("THINKING", f"{self.label}: interrupted ({exc_type.__name__})")
        elif not self.received:
            log("THINKING", f"{self.label}: no thinking text returned by model")
        return False
