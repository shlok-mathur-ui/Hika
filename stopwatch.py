"""A plain count-up stopwatch: start it, check it, stop it. Local file, no setup."""
import json
import time
from pathlib import Path

SAVED = Path.home() / ".local/share/jarvis/stopwatch.json"


def _load() -> dict:
    try:
        data = json.loads(SAVED.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(data: dict) -> None:
    SAVED.parent.mkdir(parents=True, exist_ok=True)
    tmp = SAVED.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(SAVED)


def start(now: float | None = None) -> None:
    _write({"since": now if now is not None else time.time()})


def running() -> bool:
    return isinstance(_load().get("since"), (int, float))


def elapsed(now: float | None = None) -> float:
    since = _load().get("since")
    if not isinstance(since, (int, float)):
        return 0.0
    return max(0.0, (now if now is not None else time.time()) - since)


def stop(now: float | None = None) -> float:
    """Clear the stopwatch and return how long it had been running."""
    spent = elapsed(now)
    _write({})
    return spent


def phrase(seconds: float) -> str:
    """A human reading of a span, e.g. '2 minutes 3 seconds'."""
    seconds = int(round(seconds))
    if seconds < 1:
        return "less than a second"
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    parts = []
    if hours:
        parts.append(f"{hours} hour" + ("s" if hours != 1 else ""))
    if minutes:
        parts.append(f"{minutes} minute" + ("s" if minutes != 1 else ""))
    if secs or not parts:
        parts.append(f"{secs} second" + ("s" if secs != 1 else ""))
    return " ".join(parts)
