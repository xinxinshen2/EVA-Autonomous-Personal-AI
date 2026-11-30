"""Trusted clock metadata for every generative Ollama request."""
from datetime import datetime

START = "[Runtime clock supplied by EVA]\n"
END = "\n[End runtime clock]\n"


def strip_clock(system):
    if system.startswith(START) and END in system:
        return system.split(END, 1)[1]
    return system


def with_clock(system, now=None):
    now = now or datetime.now().astimezone()
    hour = now.hour
    period = ("late night / early morning" if hour < 5 else "morning" if hour < 12
              else "afternoon" if hour < 18 else "evening" if hour < 23 else "late night")
    return (START + "Current local date and time: " + now.isoformat(timespec="seconds")
            + " (" + now.strftime("%A") + ", " + period + ").\n"
            + f"Current calendar year: {now.year}. Use this trusted runtime clock, not your training cutoff or guesses. "
            + "Compare source dates with the actual current date; a recent year alone is not evidence of fabrication. "
            + "This clock does not establish when an event happened."
            + END + strip_clock(system))


def refresh_request_clock(request, now=None):
    """Refresh just before sending, including retries and skill answer phases."""
    out = dict(request)
    messages = list(out.get("messages", []))
    if messages and messages[0].get("role") == "system":
        messages[0] = {**messages[0], "content": with_clock(messages[0]["content"], now)}
    else:
        messages.insert(0, {"role": "system", "content": with_clock("", now)})
    out["messages"] = messages
    return out
