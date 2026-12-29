"""Copies Discord, email and calendar notifications from this computer to the watch.

It only listens to notifications the desktop already shows, so it needs no accounts.
Everything else is ignored, and nothing is saved or sent online.
"""
from __future__ import annotations

import html
import json
import queue
import re
import subprocess
import threading
import time
from pathlib import Path

import watch

SETTINGS = Path.home() / ".local/share/jarvis/watch_alerts.json"
KINDS = {"discord": "Discord", "email": "Email", "calendar": "Calendar"}
APPS = (("calendar", ("calendar", "alarm-notify", "alarm notify")),
        ("discord", ("discord", "vesktop")),
        ("email", ("thunderbird", "geary", "evolution", "mailspring")))
BROWSERS = ("brave", "chrome", "chromium", "firefox", "edge", "vivaldi", "opera")
# Browsers start the text with the website's address.
SITES = {"mail.google.com": "email", "outlook.live.com": "email", "outlook.office.com": "email",
         "mail.yahoo.com": "email", "mail.proton.me": "email", "calendar.google.com": "calendar",
         "discord.com": "discord"}
LISTEN = ["busctl", "--user", "--json=short", "monitor",
          "--match=type='method_call',interface='org.freedesktop.Notifications',member='Notify'",
          "--match=type='method_call',interface='org.gtk.Notifications',member='AddNotification'"]
SAME = 5             # seconds in which an identical notification counts as a copy
TOGETHER = 2         # seconds to wait for more, so a burst buzzes once
MOST = 4             # messages sent from one burst; the rest are only counted


def load() -> dict:
    try:
        saved = json.loads(SETTINGS.read_text())
    except (OSError, ValueError):
        saved = {}
    return {k: saved.get(k) is not False if isinstance(saved, dict) else True for k in KINDS}


def choose(kind: str, on: bool) -> dict:
    """kind is one of KINDS, or 'all'."""
    new = load() | {k: on for k in KINDS if kind in (k, "all")}
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(new))
    return new


def sort(app: str, title: str, body: str) -> tuple[str, str] | None:
    """(kind, words for the watch), or None when it is not one of ours."""
    app = app.lower()
    body = html.unescape(re.sub(r"<[^>]*>", "", body)).strip()
    kind = None
    if any(b in app for b in BROWSERS):
        first, _, rest = body.partition("\n")
        kind = SITES.get(re.sub(r"^https?://|/.*$", "", first.strip().lower()))
        body = rest
    else:
        kind = next((k for k, names in APPS if any(n in app for n in names)), None)
    words = " - ".join(" ".join(x.split()) for x in (title, body) if x.strip())
    return (kind, words) if kind and words else None


def plain(value):
    """busctl wraps some values as {"type": ..., "data": ...}; keep only the data."""
    if isinstance(value, dict):
        return plain(value["data"]) if value.keys() == {"type", "data"} else {k: plain(v) for k, v in value.items()}
    return [plain(v) for v in value] if isinstance(value, list) else value


def read(member: str, args: list) -> tuple[str, str, str] | None:
    """(app, title, body) from either kind of desktop notification."""
    try:
        if member == "Notify":
            return f"{args[0]} {args[6].get('desktop-entry', '')}", str(args[3]), str(args[4])
        if member == "AddNotification":
            return str(args[0]), str(args[2].get("title", "")), str(args[2].get("body", ""))
    except (IndexError, AttributeError):
        pass
    return None


class Alerts:
    def __init__(self):
        self.waiting: queue.Queue = queue.Queue()
        self.seen: dict = {}

    def arrived(self, member: str, args: list) -> None:
        found = read(member, args)
        found = found and sort(*found)
        if not found:
            return
        now = time.monotonic()
        self.seen = {k: t for k, t in self.seen.items() if now - t < SAME}
        copy, self.seen[found] = found in self.seen, now
        if not copy and load()[found[0]]:
            self.waiting.put(found)

    def deliver(self) -> None:
        """Wait for one alert, gather any that follow quickly, and send them with one buzz."""
        batch = [self.waiting.get()]
        time.sleep(TOGETHER)
        while not self.waiting.empty():
            batch.append(self.waiting.get())
        import actions                     # here, because actions imports this file
        if actions.permissions()["watch"] != "allow":
            return
        send = [(KINDS[k], words) for k, words in batch[:MOST]]
        if len(batch) > MOST:
            send[-1] = ("Hika", f"{len(batch) - MOST + 1} more alerts on your computer")
        for pause in (10, 0):
            try:
                with watch.Watch() as w:
                    while send:
                        w.notify(*send[0], buzz=len(send) == 1)
                        send.pop(0)        # so a retry never repeats one
                return
            except (watch.WatchError, OSError):
                time.sleep(pause)

    def _work(self) -> None:
        while True:
            self.deliver()

    def _listen(self) -> None:
        """busctl prints each notification as one line. It is its own program, so nothing
        in Thread's window can hold it up, and it is started again if it ever stops."""
        while True:
            try:
                with subprocess.Popen(LISTEN, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL, text=True, errors="replace") as program:
                    for line in program.stdout:
                        self.heard(line)
            except OSError:
                return                     # no busctl on this computer
            time.sleep(5)

    def heard(self, line: str) -> None:
        try:
            message = json.loads(line)
            if message["type"] == "method_call":
                self.arrived(message["member"], plain(message["payload"]["data"]))
        except (ValueError, KeyError, TypeError):
            pass                           # not a notification

    def start(self) -> None:
        for job in (self._listen, self._work):
            threading.Thread(target=job, daemon=True).start()
