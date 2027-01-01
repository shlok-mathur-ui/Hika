"""Run shell commands the person approves, and stream the output back live.

Every command is shown and waits for a yes — this module never decides on its own to
run anything. A command runs as the person, in a working folder that carries over
between commands so `cd` sticks. Keyless and local: nothing here touches a network.

Safety here is the approval, not a blocklist: the app stages a command only when the
person asked to run it, hands back a one-time token, and the command runs only when the
page sends that token back, in the folder the person was shown. A 120s watchdog and an output cap keep
a runaway command from hanging or flooding the page.
"""
from __future__ import annotations

import codecs
import os
import re
import secrets
import select
import signal
import subprocess
import threading
import time
import unicodedata
from pathlib import Path

HOME = Path.home()
TIMEOUT = 120                      # seconds before a command is stopped
OUTPUT_CAP = 400_000               # characters of output streamed before we cut it off
LINE = 4_000                       # a longer line is shown in pieces
APPROVAL = 300                     # seconds a question stays open
HIDDEN = {"Cc", "Cf", "Cs", "Co", "Zl", "Zp"}     # characters that could disguise a command


class TerminalError(Exception):
    """A problem worth showing the person, in plain words."""


_sessions: dict[str, dict] = {}    # termid -> {"cwd": Path, "made": float}
_pending: dict[str, tuple] = {}    # token -> (termid, command, the folder shown, when)
_allowed: set[tuple[Path, str]] = set()     # (folder, command) pairs that needn't ask again
_running: subprocess.Popen | None = None
_one, _killing, _stopping = threading.Lock(), threading.Lock(), threading.Event()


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


def _cwd(termid: str) -> Path:
    return _sessions[termid]["cwd"] if termid in _sessions else HOME


def folder(termid: str) -> str:
    return _short(_cwd(termid))


def path(termid: str) -> Path:
    """The real folder the terminal is in — for checking things like whether it's a repo."""
    return _cwd(termid)


# ---- approval (a command runs only once its one-time token comes back) -------

def check(command) -> str:
    """The command, if what the person sees is exactly what would run."""
    command = command.strip() if isinstance(command, str) else ""
    if not command:
        raise TerminalError("There's no command to run.")
    if any(c not in "\n\t" and unicodedata.category(c) in HIDDEN for c in command):
        raise TerminalError("That command has hidden characters in it, so I won't run it.")
    return command


def stage(termid: str, command: str) -> str:
    """Hold a command the person asked to run, and return the token that will run it."""
    command = check(command)
    token = secrets.token_urlsafe(24)
    _pending[token] = (termid, command, _cwd(termid), time.monotonic())
    while len(_pending) > 100:
        _pending.pop(next(iter(_pending)), None)
    return token


def take(token) -> tuple[str, str]:
    """The command behind a token, once, and only in the folder the person was shown."""
    item = _pending.pop(token, None) if isinstance(token, str) else None
    if not item or time.monotonic() - item[3] > APPROVAL:
        raise TerminalError("That command approval has expired. Ask again.")
    termid, command, cwd, _ = item
    if cwd != _cwd(termid) or not cwd.is_dir():
        raise TerminalError(f"The folder has changed since I asked ({_short(cwd)}), so I didn't run it. Ask again.")
    return termid, command


def once(command: str) -> bool:
    """True for git: the same command does something different each time, so each asks."""
    return bool(re.search(r"\bgit\b", command))


def allow(termid: str, command: str) -> None:
    """Don't ask again for exactly this command in exactly this folder, until the app closes."""
    if not once(command):
        _allowed.add((_cwd(termid), command))


def allowed(termid: str, command: str) -> bool:
    return (_cwd(termid), command.strip()) in _allowed


# ---- running ----------------------------------------------------------------

def busy() -> bool:
    return _running is not None


def stop() -> None:
    """End the running command, and everything it started."""
    _stopping.set()
    if proc := _running:
        _kill(proc)


def _ended(proc: subprocess.Popen) -> bool:
    """True once the command is over. It is not cleared away yet, so its group number
    can't pass to some other program before _kill has used it."""
    if proc.returncode is not None:
        return True
    try:
        return os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None
    except ChildProcessError:
        return True


def _kill(proc: subprocess.Popen) -> None:
    """End the command's whole group: politely, then for good."""
    with _killing:
        if proc.returncode is not None:              # already cleared away
            return
        try:
            os.killpg(proc.pid, signal.SIGTERM)
            for _ in range(10):
                if _ended(proc):
                    break
                time.sleep(0.05)
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


def run(termid: str, command: str, on_line, on_wait=lambda: None) -> int:
    """Run one command in the session's folder, streaming its output line by line to
    on_line(text). on_wait() is called every second without output; either may raise to stop
    the command. `cd` carries over. Returns the exit code: 124 when it ran too long, 130 when
    it was stopped. What the command leaves in the background ends with it."""
    global _running
    command = check(command)
    if not _one.acquire(blocking=False):
        raise TerminalError("Another command is still running. Stop it first.")
    proc, ends = None, []
    try:
        _stopping.clear()
        s = _sessions.setdefault(termid, {"cwd": HOME, "made": time.time()})
        if not s["cwd"].is_dir():
            s["cwd"] = HOME
        # The last folder comes back through a pipe of its own, never mixed with the output.
        ends = list(os.pipe())
        wrapped = f"trap 'printf %s \"$PWD\" >&{ends[1]}' EXIT\n{command}"
        env = {**os.environ, "PAGER": "cat", "GIT_PAGER": "cat", "TERM": "dumb", "GIT_TERMINAL_PROMPT": "0"}
        try:
            proc = subprocess.Popen(
                ["bash", "-c", wrapped], cwd=str(s["cwd"]), stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                start_new_session=True, env=env, pass_fds=(ends[1],))
        except (OSError, ValueError) as e:
            raise TerminalError(f"Couldn't start the command ({e.__class__.__name__}).")
        _running = proc
        os.close(ends.pop())
        why = _stream(proc, on_line, on_wait)
        _kill(proc)
        code = proc.wait()
        os.set_blocking(ends[0], False)
        try:
            spot = os.read(ends[0], 8192).decode("utf-8", "surrogateescape")
        except BlockingIOError:
            spot = ""
        if spot and Path(spot).is_dir():
            s["cwd"] = Path(spot)
        if why == "time":
            on_line(f"[stopped after {TIMEOUT}s]")
            return 124
        if why == "stop":
            on_line("[stopped]")
            return 130
        return code
    finally:
        if proc:
            _kill(proc)
            proc.wait()
            proc.stdout.close()
        for end in ends:
            os.close(end)
        _running = None
        _one.release()


def _stream(proc: subprocess.Popen, on_line, on_wait) -> str:
    """Pass the output on until the command ends. Returns why it was cut short, or "".
    Reads in pieces, so output without line breaks can't fill the memory."""
    decode = codecs.getincrementaldecoder("utf-8")("replace").decode
    out, rest, sent = proc.stdout.fileno(), "", 0
    os.set_blocking(out, False)
    until, quiet, ended = time.monotonic() + TIMEOUT, time.monotonic(), None
    while True:
        over = _ended(proc)                          # before reading, so nothing is missed
        if _stopping.is_set():
            return "stop"
        if over and time.monotonic() - (ended := ended or time.monotonic()) > 1:
            return ""                                # only something in the background still writes
        if time.monotonic() > until:
            return "time"
        try:
            select.select([out], [], [], 0 if over else 0.1)
            data = os.read(out, 65536)
        except BlockingIOError:
            data = None
        if data:
            quiet = time.monotonic()
            *lines, rest = (rest + decode(data)).split("\n")
            while len(rest) > LINE:
                lines.append(rest[:LINE])
                rest = rest[LINE:]
            for line in lines:
                sent += len(line) + 1
                if sent > OUTPUT_CAP:
                    on_line("[output cut off — too long]")
                    return "cap"
                on_line(line)
        elif over:
            if rest:
                on_line(rest)
            return ""
        elif data == b"":                            # closed its output, still working
            time.sleep(0.1)
        if time.monotonic() - quiet > 1:
            quiet = time.monotonic()
            on_wait()
