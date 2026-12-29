"""Hold Alt in any app to talk to Hika.

An app can't see keys pressed in other windows, so a small add-on for the GNOME desktop
(holdkey.js) tells Hika when Alt goes down and up. It never sees which other keys are typed.
The two talk through a private socket that only this person's programs can open.
"""
from __future__ import annotations

import contextlib
import json
import os
import queue
import shutil
import socket
import subprocess
import threading
from pathlib import Path

NAME = "hold-to-talk@hika.local"
FOLDER = Path.home() / ".local/share/gnome-shell/extensions" / NAME
ADDON = Path(__file__).resolve().with_name("holdkey.js")
ABOUT = {"uuid": NAME, "name": "Hika: hold Alt to talk", "version": 1,
         "description": "Tells Hika when Alt is held on its own. It never sees other keys.",
         "shell-version": ["47", "48", "49", "50"]}


class HoldKeyError(Exception):
    """A problem worth showing to the person, in plain words."""


def available() -> bool:
    return "GNOME" in os.environ.get("XDG_CURRENT_DESKTOP", "") and bool(shutil.which("gnome-extensions"))


def _setting(*command) -> str:
    try:
        done = subprocess.run(["gsettings", *command], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError) as e:
        raise HoldKeyError("The desktop's settings didn't answer.") from e
    if done.returncode:
        raise HoldKeyError("The desktop didn't accept the change.")
    return done.stdout.strip()


def _names(key: str) -> list[str]:
    text = _setting("get", "org.gnome.shell", key).removeprefix("@as ")
    return json.loads(text.replace("'", '"'))


def _put(key: str, names: list[str]) -> None:
    _setting("set", "org.gnome.shell", key, "[" + ", ".join(f"'{n}'" for n in names) + "]")


def state() -> str:
    """none (can't work here), off, soon (after the next login) or on"""
    if not available():
        return "none"
    try:
        if not (FOLDER / "extension.js").exists() or NAME not in _names("enabled-extensions"):
            return "off"
        done = subprocess.run(["gnome-extensions", "info", NAME], capture_output=True, text=True, timeout=5,
                              env=os.environ | {"LC_ALL": "C"})
    except (HoldKeyError, ValueError, OSError, subprocess.SubprocessError):
        return "off"
    return "on" if "State: ACTIVE" in done.stdout or "State: ENABLED" in done.stdout else "soon"


def switch(on: bool) -> str:
    """Adds the add-on to the desktop, or takes it away again. Only ever at the person's own press."""
    if not available():
        raise HoldKeyError("Holding Alt works only on the GNOME desktop.")
    try:
        if on:
            FOLDER.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ADDON, FOLDER / "extension.js")
            (FOLDER / "metadata.json").write_text(json.dumps(ABOUT, indent=2))
        others = [n for n in _names("enabled-extensions") if n != NAME]
        _put("enabled-extensions", others + [NAME] * on)
        if on and NAME in (blocked := _names("disabled-extensions")):
            _put("disabled-extensions", [n for n in blocked if n != NAME])
        if not on:
            for file in ("extension.js", "metadata.json"):
                (FOLDER / file).unlink(missing_ok=True)
            with contextlib.suppress(OSError):
                FOLDER.rmdir()
    except (OSError, ValueError) as e:
        raise HoldKeyError("The add-on could not be changed.") from e
    return state()


class Key:
    """Passes on what the add-on says: down, up, or cancel."""

    def __init__(self):
        self._pages: list[queue.Queue] = []
        self._link = None
        self._lock = threading.Lock()

    def start(self) -> None:
        folder = os.environ.get("XDG_RUNTIME_DIR")
        if not folder:
            return
        path = os.path.join(folder, "hika-hold.sock")
        server = socket.socket(socket.AF_UNIX)
        try:
            with socket.socket(socket.AF_UNIX) as probe:
                probe.settimeout(1)
                if probe.connect_ex(path) == 0:
                    server.close()
                    return                      # another copy of the app has it
            Path(path).unlink(missing_ok=True)
            server.bind(path)
            os.chmod(path, 0o600)
            server.listen(2)
        except OSError:
            server.close()
            return
        threading.Thread(target=self._serve, args=(server,), daemon=True).start()

    def _serve(self, server) -> None:
        while True:
            try:
                link, _ = server.accept()
            except OSError:
                return
            threading.Thread(target=self._follow, args=(link,), daemon=True).start()

    def _follow(self, link) -> None:
        held = False
        with link, link.makefile("r", encoding="ascii", errors="replace") as words:
            with contextlib.suppress(OSError):
                for word in iter(lambda: words.readline(16), ""):
                    word = word.strip()
                    if word == "down" and not held:
                        held = True
                        with self._lock:
                            self._link = link
                        self._tell("down")
                    elif word in ("up", "cancel") and held:
                        held = False
                        self._tell(word)
            if held:                            # the add-on went away in the middle
                self._tell("cancel")
            with self._lock:
                if self._link is link:
                    self._link = None

    def _tell(self, word: str) -> None:
        for page in self._pages[-1:]:           # one window answers, not every open one
            page.put(word)

    def listening(self) -> None:
        """The microphone is open, so the add-on can say so on screen."""
        with self._lock, contextlib.suppress(OSError):
            if self._link:
                self._link.sendall(b"listening\n")

    def watch(self):
        """Yields each word for one page, and None now and then to see if it's still there."""
        page: queue.Queue = queue.Queue()
        self._pages.append(page)
        try:
            while True:
                try:
                    yield page.get(timeout=15)
                except queue.Empty:
                    yield None
        finally:
            self._pages.remove(page)


key = Key()
