"""Notices when the app's own files have changed, so an open window can take them in."""
from __future__ import annotations

import hashlib
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
WEB = ("index.html", "style.css", "ui.js", "themes.js", "widgets.js", "studio.js", "icon.png")
SETTLED = 3                    # seconds without a change, so a half-copied update is left alone
again = threading.Event()      # set when the app should close and start itself anew


def _code() -> list[Path]:
    return sorted(f for f in HERE.glob("*.py") if f.name != "test_app.py")


def _mark(files) -> tuple[str, float]:
    """(a short mark that changes with the files, when the newest one was written)"""
    mark, newest = hashlib.sha256(), 0.0
    for file in files:
        try:
            facts = file.stat()
        except OSError:
            continue
        mark.update(f"{file.name} {facts.st_mtime_ns} {facts.st_size}\n".encode())
        newest = max(newest, facts.st_mtime)
    return mark.hexdigest()[:12], newest


STARTED = _mark(_code())[0]
_broken = ""                   # the mark of code that would not start


def state() -> dict:
    """page: changes when the page should reload. restart: True when the app itself has changed."""
    page, a = _mark(HERE / name for name in WEB)
    code, b = _mark(_code())
    settled = abs(time.time() - max(a, b)) > SETTLED
    return {"page": page if settled else "", "restart": settled and code not in (STARTED, _broken)}


def ready() -> bool:
    """True when there is new code and all of it can at least be read by Python."""
    global _broken
    if not state()["restart"]:
        return False
    mark = _mark(_code())[0]
    try:
        for file in _code():
            compile(file.read_bytes(), str(file), "exec")
    except (OSError, SyntaxError, ValueError):
        _broken = mark         # stay on the working version until the files change again
        return False
    return True
