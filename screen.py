"""Finds buttons on the screen by name, through the desktop's accessibility service.

A helper process, because that service's library ends the whole program when it
isn't there. One question per line in, one answer per line out:

  {"find": "Night Light", "where": "shell"}   -> {"name", "role", "x", "y", "width", "height"}
                                              or {"missing": why}, and for "off screen" where to scroll
  {"screen": true}                            -> {"width", "height"}

"where" is "shell" (top bar, dock, menus) or an app's name, or "" for both the
shell and the window in front. Only names and places of buttons are read, and
nothing is kept or sent.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
from pathlib import Path

PRESSABLE = {"button", "push button", "toggle button", "check box", "radio button", "switch", "menu",
             "menu item", "check menu item", "radio menu item", "link", "tab", "page tab", "list item",
             "combo box", "entry", "text", "slider", "split button", "spin button", "tree item"}
DEEPEST, MOST, REPLY = 30, 4000, 15
PERFECT = 13               # the exact name, on something that can be pressed


class ScreenError(Exception):
    """A problem worth showing to the person, in plain words."""


class Screen:
    """The app's side."""

    def __init__(self):
        self._process = subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve())], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        if not self._ask({"screen": True}).get("width"):
            self.close()
            raise ScreenError(
                "I can't see the buttons on your screen yet. Log out and back in once, then ask me again.")

    def _ask(self, question: dict) -> dict:
        p = self._process
        late = threading.Timer(REPLY, p.kill)      # an app that hangs must not hang Hika
        late.start()
        try:
            p.stdin.write(json.dumps(question) + "\n")
            p.stdin.flush()
            return json.loads(p.stdout.readline() or "{}")
        except (OSError, ValueError):
            return {}
        finally:
            late.cancel()

    def size(self) -> tuple[int, int]:
        got = self._ask({"screen": True})
        return got.get("width", 0), got.get("height", 0)

    def find(self, name: str, where: str = "") -> dict:
        return self._ask({"find": name, "where": where}) or {"missing": "gone"}

    def close(self) -> None:
        p = self._process
        p.stdin.close()
        p.stdout.close()
        try:
            p.wait(2)
        except subprocess.TimeoutExpired:
            p.kill()


# ---- the helper -----------------------------------------------------------

def plain(text: str) -> str:
    """Names compared without dashes, dots or capitals: "Wi–Fi" is "wifi"."""
    return re.sub(r"[\W_]+", "", text.lower())


def score(wanted: str, name: str, role: str) -> int:
    """How well a thing on screen fits what was asked for. 0 is not at all."""
    a, b = plain(wanted), plain(name)
    if not a or not b:
        return 0
    fit = 6 if a == b else 3 if b.startswith(a) else 2 if a in b and len(b) < 4 * len(a) + 8 else 0
    return fit and fit * 2 + (role in PRESSABLE)


def main() -> None:
    os.environ["GDK_BACKEND"] = "x11"
    import gi
    gi.require_version("Atspi", "2.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Atspi, Gdk, GLib
    Gdk.init([])
    Atspi.init()
    Atspi.set_timeout(4000, 8000)
    monitor = Gdk.Display.get_default().get_primary_monitor() or Gdk.Display.get_default().get_monitor(0)
    whole, work = monitor.get_geometry(), monitor.get_workarea()
    WINDOW, SCREEN, State = Atspi.CoordType.WINDOW, Atspi.CoordType.SCREEN, Atspi.StateType

    def children(o):
        for i in range(min(o.get_child_count(), 300)):
            try:
                child = o.get_child_at_index(i)
            except GLib.Error:
                continue
            if child is not None:
                yield child

    def has(o, state):
        return o.get_state_set().contains(state)

    def box(o, kind):
        part = o.get_component_iface()
        r = part.get_extents(kind) if part else None
        return (r.x, r.y, r.width, r.height) if r and r.width > 0 and r.height > 0 else None

    def describe(o, r, place):
        """The button itself, when only the words on it matched, and the menu it is in."""
        answer = {"name": o.get_name()}
        chain, parent = [o], o
        while len(chain) < 14 and (parent := parent.get_parent()) is not None:
            chain.append(parent)
        for part in chain[:5]:
            if part.get_role_name() in PRESSABLE and (bigger := place(part)):
                if bigger[2] <= whole.width / 2 and bigger[3] <= 200:
                    o, r = part, bigger
                    break
        around = [b for part in chain if (b := place(part))
                  and b[2] < whole.width * .6 and b[3] > 100]
        if around:
            answer["menu"] = max(around, key=lambda b: b[2] * b[3])
        return answer | {"role": o.get_role_name(), "x": r[0], "y": r[1], "width": r[2], "height": r[3],
                         "checked": has(o, State.CHECKED) or has(o, State.PRESSED)}

    def look(top, wanted, place):
        """The best match under top, as (score, answer)."""
        best, stack, seen, below = (0, None), [(top, 0)], 0, (0, None)
        while stack and seen < MOST and best[0] < PERFECT:
            o, depth = stack.pop()
            seen += 1
            try:
                name, role = o.get_name() or "", o.get_role_name()
                fit = score(wanted, name, role)
                if fit > best[0] and has(o, State.SHOWING) and (r := place(o)):
                    best = fit, describe(o, r, place)
                elif fit > max(best[0], below[0]) and fit >= 12 and place is not shell_place and (
                        r := place(o, True)):
                    # Further down a list. The wheel, above this spot, brings it into view.
                    middle = work.y + work.height / 2
                    below = fit, {"missing": "off screen", "at": [r[0] + r[2] / 2, middle],
                                  "down": r[1] > middle}
                if depth < DEEPEST:
                    stack += [(c, depth + 1) for c in children(o)]
            except GLib.Error:
                continue
        return best if best[0] >= below[0] else below

    def on_screen(r):
        x, y = r[0] + r[2] / 2, r[1] + r[3] / 2
        return whole.x <= x < whole.x + whole.width and whole.y <= y < whole.y + whole.height

    def shell_place(o):
        r = box(o, SCREEN)
        return r if r and on_screen(r) else None

    def window_place(frame):
        """Where this window's things are, or None when only a full-size window would tell."""
        size, corner = box(frame, WINDOW), box(frame, SCREEN)
        if not size:
            return None
        if corner and (corner[0] or corner[1]):            # an X11 app says where it is
            return lambda o, any=False: (r := box(o, SCREEN)) and (any or on_screen(r)) and r
        for area in (work, whole):
            if abs(size[2] - area.width) <= 2 and abs(size[3] - area.height) <= 2:
                def place(o, any=False):
                    r = box(o, WINDOW)
                    r = r and (r[0] + area.x, r[1] + area.y, r[2], r[3])
                    return r if r and (any or on_screen(r)) else None
                return place
        return None

    def find(wanted, where):
        desktop, best, hidden = Atspi.get_desktop(0), (0, None), None
        for app in children(desktop):
            name = app.get_name() or ""
            shell = name == "gnome-shell"
            if name == "hika.py" or (where == "shell") > shell or (
                    where not in ("", "shell") and plain(where) not in plain(name)):
                continue
            if shell:
                got = look(app, wanted, shell_place)
                best = max(best, got, key=lambda g: g[0])
                continue
            for frame in children(app):
                if where == "" and not has(frame, State.ACTIVE):
                    continue
                place = window_place(frame)
                if place:
                    got = look(frame, wanted, place)
                    if got[0] and where == "":
                        got = got[0] + 1, got[1]           # the window in front wins a tie
                    best = max(best, got, key=lambda g: g[0])
                elif look(frame, wanted, lambda o, any=False: (0, 0, 1, 1))[0]:
                    hidden = "not full size"
        return best[1] or {"missing": hidden or "not there"}

    for line in sys.stdin:
        question = json.loads(line)
        if question.get("screen"):
            Atspi.get_desktop(0).get_child_count()
            answer = {"width": whole.x + whole.width, "height": whole.y + whole.height}
        else:
            try:
                answer = find(str(question.get("find", "")), str(question.get("where", "")))
            except GLib.Error:
                answer = {"missing": "not there"}
        print(json.dumps(answer), flush=True)


if __name__ == "__main__":
    main()
