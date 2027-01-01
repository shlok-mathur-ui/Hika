"""Run shell commands the person approves, and stream the output back live.

Every command is shown and waits for a yes — this module never decides on its own to
run anything. A command runs as the person, in a working folder that carries over
between commands so `cd` sticks. Keyless and local: nothing here touches a network.

Safety here is the approval, not a blocklist: the app stages a command only when the
person asked to run it, hands back a one-time token, and the command runs only when the
page sends that token back (a deny just drops it). A 120s watchdog and an output cap keep
a runaway command from hanging or flooding the page.
"""
from __future__ import annotations

import os
import secrets
import signal
import subprocess
import threading
import time
from pathlib import Path

HOME = Path.home()
TIMEOUT = 120                      # seconds before a command is stopped
OUTPUT_CAP = 400_000               # characters of output streamed before we cut it off
MARK = "\x1e_cwd:"                 # how a command reports its final folder, out of band


class TerminalError(Exception):
    """A problem worth showing the person, in plain words."""


_sessions: dict[str, dict] = {}    # termid -> {"cwd": Path, "made": float}
_pending: dict[str, tuple[str, str]] = {}   # token -> (termid, command)
_trusted = False                   # "run this session's commands without asking each time"


# ---- sessions (a terminal keeps its folder between commands) ----------------

def _short(p: Path) -> str:
    if p == HOME:
        return "~"
    try:
        return "~/" + str(p.relative_to(HOME))
    except ValueError:
        return str(p)


_active: str | None = None


def open_session() -> str:
    tid = "t_" + secrets.token_hex(5)
    _sessions[tid] = {"cwd": HOME, "made": time.time()}
    while len(_sessions) > 20:
        del _sessions[min(_sessions, key=lambda t: _sessions[t]["made"])]
    return tid


def current() -> str:
    """The terminal in use, opening one the first time. One is plenty for now."""
    global _active
    if _active is None or _active not in _sessions:
        _active = open_session()
    return _active


def folder(termid: str) -> str:
    s = _sessions.get(termid)
    return _short(s["cwd"]) if s else "~"


# ---- approval (a command runs only once its one-time token comes back) -------

def stage(termid: str, command: str) -> str:
    """Hold a command the person asked to run, and return the token that will run it."""
    token = secrets.token_urlsafe(12)
    _pending[token] = (termid, command)
    while len(_pending) > 100:
        _pending.pop(next(iter(_pending)))
    return token


def take(token) -> tuple[str, str]:
    item = _pending.pop(token, None) if isinstance(token, str) else None
    if not item:
        raise TerminalError("That command approval has expired. Ask again.")
    return item


def trust(on: bool) -> None:
    global _trusted
    _trusted = bool(on)


def trusted() -> bool:
    return _trusted


# ---- running ----------------------------------------------------------------

def _kill(proc: subprocess.Popen) -> None:
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        time.sleep(0.2)
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        pass


def run(termid: str, command: str, on_line) -> int:
    """Run one command in the session's folder, streaming each line of combined output to
    on_line(text). Updates the session's folder so `cd` carries over. Returns the exit code
    (124 if it was stopped for running too long)."""
    command = (command or "").strip()
    if not command:
        raise TerminalError("There's no command to run.")
    s = _sessions.get(termid)
    if s is None:
        termid = open_session()
        s = _sessions[termid]
    if not s["cwd"].is_dir():
        s["cwd"] = HOME
    # After the command, report the final folder on its own marked line so `cd` sticks,
    # and pass the command's own exit code straight through.
    wrapped = f"{command}\n__rc=$?; printf '%s%s\\n' '{MARK}' \"$PWD\"; exit $__rc"
    env = {**os.environ, "PAGER": "cat", "GIT_PAGER": "cat", "TERM": "dumb"}
    try:
        proc = subprocess.Popen(
            ["bash", "-c", wrapped], cwd=str(s["cwd"]),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1, start_new_session=True, env=env)
    except OSError as e:
        raise TerminalError(f"Couldn't start the command ({e.__class__.__name__}).")

    timed_out = threading.Event()
    timer = threading.Timer(TIMEOUT, lambda: (timed_out.set(), _kill(proc)))
    timer.start()
    sent = 0
    try:
        for line in proc.stdout:
            if line.startswith(MARK):                      # the final-folder marker
                spot = Path(line[len(MARK):].strip())
                if spot.is_dir():
                    s["cwd"] = spot
                continue
            line = line.rstrip("\n")
            if sent <= OUTPUT_CAP:
                sent += len(line) + 1
                on_line(line if sent <= OUTPUT_CAP else "[output cut off — too long]")
                if sent > OUTPUT_CAP:
                    _kill(proc)
                    break
        code = proc.wait()
    except OSError:
        code = 1
    finally:
        timer.cancel()
        if proc.poll() is None:
            _kill(proc)
        if proc.stdout:
            proc.stdout.close()
    if timed_out.is_set():
        on_line(f"[stopped after {TIMEOUT}s]")
        return 124
    return code
