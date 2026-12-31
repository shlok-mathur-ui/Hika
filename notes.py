"""Little things Hika remembers for you: "remember that the bins go out Tuesday".

Plain local file, no setup. Not secrets, so not the keyring.
"""
import json
import re
import secrets
import time
from pathlib import Path

SAVED = Path.home() / ".local/share/jarvis/notes.json"
_STOP = {"the", "a", "an", "my", "your", "about", "that", "this", "is", "are",
         "was", "to", "of", "on", "in", "for", "and", "it", "do", "you", "i"}


class NoteError(Exception):
    """A problem worth showing to the person, in plain words."""


def _load() -> list:
    try:
        data = json.loads(SAVED.read_text())
        return [n for n in data if isinstance(n, dict) and n.get("text")] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _write(items: list) -> None:
    SAVED.parent.mkdir(parents=True, exist_ok=True)
    tmp = SAVED.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, indent=2))
    tmp.replace(SAVED)


def remember(text: str) -> dict:
    """Save a note. Returns the new state."""
    text = re.sub(r"\s+", " ", (text or "").strip())
    if len(text) < 2:
        raise NoteError("There's nothing in that note to remember.")
    items = _load()
    items.append({"id": secrets.token_hex(6), "text": text[:500], "made": time.time()})
    _write(items)
    return state()


def _words(text: str) -> set:
    return {w for w in re.findall(r"[\w']+", text.lower()) if w not in _STOP and len(w) > 1}


def recall(query: str) -> list:
    """Notes that match the query, newest first. Empty query returns them all."""
    items = sorted(_load(), key=lambda n: n.get("made", 0), reverse=True)
    query = (query or "").strip().lower()
    if not query:
        return items
    want = _words(query)
    hits = [n for n in items if query in n["text"].lower() or (want & _words(n["text"]))]
    return hits


def forget(query: str) -> dict:
    """Drop notes matching the query (by text or id). Returns the new state."""
    gone = {n["id"] for n in recall(query)} | {(query or "").strip()}
    _write([n for n in _load() if n["id"] not in gone])
    return state()


def everyone() -> list:
    """Every note, newest first."""
    return sorted(_load(), key=lambda n: n.get("made", 0), reverse=True)


def state() -> dict:
    return {"notes": everyone()}
