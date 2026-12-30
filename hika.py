#!/usr/bin/env python3
"""Hika on your desktop, behind your windows, while the app is open.

The app starts this file as a helper and tells it what to do, one line of JSON at
a time. When the app closes, the line goes quiet and Hika leaves too.
Drag him to put him somewhere; click him and he waves.
"""
from __future__ import annotations

import json
import math
import os
import random
import subprocess
import sys
import threading
import time
from pathlib import Path

import drawing

FILE = Path.home() / ".local/share/jarvis/hika.json"
SIZES = {"small": 0.34, "normal": 0.45, "large": 0.64, "huge": 1.0}
USUAL = {"show": True, "size": "normal", "walks": True, "spot": None}
MOODS = ("calm", "happy", "thinking", "listening", "annoyed")
GRUMPY = ("Hey!", "Stop it!", "Hmph!", "Quit poking!", "Rude!", "That tickles!", "Oi!", "Not again!")
GRUMPIER = ("STOP IT!", "Grrr!", "I'm busy!", "Leave me alone!", "Enough!", ">:(")
IDLE_BUBBLES = ("hi~", "psst!", "hehe", "hmm...", "working?", "click me!", "boop", "la la la~",
                "whatcha up to?", "i'm here!", "nice day!", "^_^", "zzz...", "?")
BOX = (390, 520)           # the space he needs, in drawing units; his feet are at FEET
FEET = (195, 500)
SHOULDER, STICK = 212, 178    # height of his shoulder, and how far the stick reaches
SPEED = 150                # how fast he walks, in screen points a second


def load() -> dict:
    try:
        raw = json.loads(FILE.read_text())
    except (OSError, ValueError):
        raw = {}
    return clean(raw if isinstance(raw, dict) else {})


def clean(raw: dict) -> dict:
    spot = raw.get("spot")
    good = (isinstance(spot, list) and len(spot) == 2
            and all(isinstance(n, (int, float)) and abs(n) < 100_000 for n in spot))
    pick = lambda key, options: raw[key] if isinstance(raw.get(key), str) and raw[key] in options else USUAL[key]
    return {"show": raw.get("show") is not False, "walks": raw.get("walks") is not False,
            "size": pick("size", SIZES),
            "spot": [int(n) for n in spot] if good else None}


def save(changes: dict) -> dict:
    new = clean(load() | {k: v for k, v in changes.items() if k in USUAL})
    FILE.parent.mkdir(parents=True, exist_ok=True)
    part = FILE.with_suffix(".new")
    part.write_text(json.dumps(new))
    os.replace(part, FILE)
    return new


def available() -> bool:
    if not sys.platform.startswith("linux") or not os.environ.get("DISPLAY"):
        return False
    try:
        import cairo  # noqa: F401
        import gi
        gi.require_version("Gtk", "3.0")
        return True
    except (ImportError, ValueError):
        return False


class Helper:
    """The app's side: starts Hika and passes messages on."""

    def __init__(self):
        self._lock = threading.Lock()
        self._process = None
        self.wanted = False        # True while the app's window is open

    def tell(self, **message) -> None:
        """Say something to him. Does nothing when he is not on screen."""
        with self._lock:
            self._write(message)

    def _write(self, message: dict) -> None:
        if self._process and self._process.poll() is None:
            try:
                self._process.stdin.write(json.dumps(message).encode() + b"\n")
                self._process.stdin.flush()
            except OSError:
                pass

    def refresh(self) -> None:
        """Bring him in, send him away or change his size, as saved."""
        chosen = load()
        with self._lock:
            alive = self._process and self._process.poll() is None
            if self.wanted and chosen["show"] and not alive and available():
                self._process = subprocess.Popen(
                    [sys.executable, str(Path(__file__).resolve())], stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            elif alive and not (self.wanted and chosen["show"]):
                self._process.stdin.close()        # he waves and goes
                self._process = None
            else:
                self._write({"choices": chosen})

    def close(self) -> None:
        self.wanted = False
        self.refresh()


helper = Helper()


# ---- his side ----
class Mind:
    """Decides, a few dozen times a second, how he stands and where he goes."""

    def __init__(self, choices: dict, spot: tuple, area: tuple):
        self.choices, self.area = choices, area           # area: x, y, width, height for his feet
        self.x, self.y = spot
        self.goal = None
        self.pose = drawing.Pose()
        self.mood, self.voice, self.heard = "calm", 0.0, 0.0
        self.way = 1.0
        self.time = 0.0
        self.next_blink, self.next_stroll = 2.0, 14.0
        self.wave_until = 2.2                             # says hello
        self.glance, self.next_glance = (0.0, 0.0), 1.0
        self.sent_home = False
        self.lesson, self.back = None, None               # what he is pointing at, and where he was
        self.scale = 0.56
        self.held = False
        self.mood_until = 0.0
        self.say_text, self.bubble, self.bubble_until = "", "", 0.0
        self.next_bubble = 8.0
        self.annoy_count, self.last_annoy = 0, -9.0

    def hear(self, message: dict) -> None:
        if message.get("mood") in MOODS:
            self.mood = message["mood"]
        if isinstance(message.get("mouth"), (int, float)):
            self.voice, self.heard = max(0.0, min(1.0, message["mouth"])), self.time
        if isinstance(message.get("say"), str):
            self.say_text = " ".join(message["say"].split())[:48]
        if "guide" in message:
            self.point_at(message["guide"])
        if message.get("wave"):
            self.wave_until = self.time + 2
        if isinstance(message.get("choices"), dict):
            self.sent_home = bool(self.choices["spot"]) and not message["choices"].get("spot")
            self.choices = clean(message["choices"])

    def annoy(self) -> None:
        """A click on her: she gets annoyed and grumbles for a moment."""
        now = self.time
        self.annoy_count = self.annoy_count + 1 if now - self.last_annoy < 2.5 else 1
        self.last_annoy = now
        self.mood, self.mood_until = "annoyed", now + 1.7
        self.wave_until = 0
        lines = GRUMPIER if self.annoy_count >= 3 else GRUMPY
        self.bubble, self.bubble_until = random.choice(lines), now + 1.7

    def point_at(self, told) -> None:
        """told: {"to": the button, "at": the cursor}, or None when the lesson is over."""
        if not told:
            if self.lesson:
                self.lesson, self.goal, self.back = None, self.back, None
            return
        if not self.lesson:
            self.back = (self.x, self.y)
            self.wave_until = 0
        fresh = not self.lesson or self.lesson["to"] != told["to"]
        self.lesson = told
        if fresh:
            # Beside the button on the roomier side, close enough for the stick.
            (tx, ty), (left, top, wide, high) = told["to"], self.area
            side = -1 if tx > left + wide / 2 else 1
            reach, k = STICK * self.scale, self.scale
            x, y = tx + side * reach * 0.86, ty + reach * 0.5 + SHOULDER * k
            if menu := told.get("menu"):
                x = menu[0] - reach if side < 0 else menu[0] + menu[2] + reach
            self.goal = (max(left, min(left + wide, x)), max(top, min(top + high, y)))

    def busy(self) -> bool:
        """True when he needs smooth, frequent pictures."""
        p = self.pose
        return bool(self.goal or self.lesson or p.point > 0.02 or p.walk > 0.02 or p.mouth > 0.02 or p.wave > 0.02 or self.voice
                    or self.wave_until > self.time or abs(p.face - self.way) > 0.02
                    or bool(self.bubble) or self.mood == "annoyed")

    def eyes(self) -> bool:
        """True while he blinks or looks around."""
        p = self.pose
        return p.blink > 0.02 or self.time > self.next_blink or any(
            abs(a - b) > 0.03 for a, b in zip(p.look, self.glance))

    def step(self, dt: float) -> None:
        self.time += dt
        now, p = self.time, self.pose
        near = lambda rate: 1 - math.exp(-dt * rate)
        p.time = now
        if now - self.heard > 0.4:
            self.voice = 0.0                              # no news: he has stopped talking
        talking = self.voice > 0.02 or p.mouth > 0.12
        p.mouth += (self.voice - p.mouth) * near(22)
        if self.mood == "annoyed" and now > self.mood_until:
            self.mood = "calm"
        p.mood = "happy" if (talking or p.wave > 0.3) and self.mood == "calm" else self.mood
        if self.mood == "annoyed":
            pass                                          # the grumpy bubble is already set
        elif talking and self.say_text:
            self.bubble, self.bubble_until = self.say_text, now + 0.6
        else:
            if not talking:
                self.say_text = ""
            if (self.mood == "calm" and not self.goal and not self.lesson
                    and now > self.next_bubble and now > self.bubble_until):
                self.bubble = random.choice(IDLE_BUBBLES)
                self.bubble_until = now + random.uniform(2.6, 3.8)
                self.next_bubble = now + random.uniform(10, 22)
        if now > self.bubble_until:
            self.bubble = ""
        p.bubble = self.bubble

        # Eyes
        if now > self.next_blink:
            p.blink = min(1.0, p.blink + dt * 14)
            if p.blink >= 1:
                self.next_blink = now + random.choice((0.25, 2.5, 3.5, 5))
        else:
            p.blink = max(0.0, p.blink - dt * 9)
        if now > self.next_glance:
            self.glance = (0, 0) if talking else (random.uniform(-0.7, 0.7), random.uniform(-0.3, 0.4))
            self.next_glance = now + random.uniform(1.2, 4)
        p.look = tuple(a + (b - a) * near(9) for a, b in zip(p.look, self.glance))
        p.wave += ((1.0 if self.wave_until > now else 0.0) - p.wave) * near(6)

        # Pointing at the cursor
        p.point += ((1.0 if self.lesson else 0.0) - p.point) * near(6)
        if self.lesson:
            dx = self.lesson["at"][0] - self.x
            dy = self.lesson["at"][1] - (self.y - SHOULDER * self.scale)
            turn = math.atan2(dy, dx) - p.aim
            p.aim += math.atan2(math.sin(turn), math.cos(turn)) * near(9)
            if not self.goal and abs(dx) > 12:
                self.way = math.copysign(1.0, dx)
            self.next_stroll = now + 14

        # Walking
        calm = self.mood == "calm" and not talking and not self.goal and not self.held
        if calm and self.choices["walks"] and now > self.next_stroll:
            left, width = self.area[0], self.area[2]
            far = random.uniform(-260, 260)
            if abs(far) > 60:
                self.goal = (max(left, min(left + width, self.x + far)), self.y)
            self.next_stroll = now + random.uniform(18, 45)
        want = 0.0
        if self.goal and not self.held:
            dx, dy = self.goal[0] - self.x, self.goal[1] - self.y
            far = math.hypot(dx, dy)
            hurry = 2.6 if self.lesson or far > 300 and abs(dy) > 5 else 1.0
            if far < 2:
                self.x, self.y = self.goal
                self.goal = None
            else:
                want = min(1.0, far / 90 + 0.12)          # slows down before he arrives
                go = min(far, SPEED * hurry * p.walk * want * dt + 0.2)
                self.x += dx / far * go
                self.y += dy / far * go
                if abs(dx) > 4:
                    self.way = math.copysign(1.0, dx)
        p.walk += ((max(want, 0.35) if want else 0.0) - p.walk) * near(4)
        p.step += dt * 9.5 * max(p.walk, 0.0)
        if p.walk < 0.03 and not self.goal:
            p.step = 0.0
        p.face += (self.way - p.face) * near(7)


def clickable(window: int, x: int, y: int, width: int, height: int) -> None:
    """Only this part of an X11 window takes clicks. Asked of X directly, because
    GTK needs an extra package for it."""
    import ctypes
    import ctypes.util

    class Rectangle(ctypes.Structure):
        _fields_ = [("x", ctypes.c_short), ("y", ctypes.c_short),
                    ("width", ctypes.c_ushort), ("height", ctypes.c_ushort)]
    try:
        x11 = ctypes.CDLL(ctypes.util.find_library("X11"))
        shape = ctypes.CDLL(ctypes.util.find_library("Xext"))
    except (OSError, TypeError):
        return
    x11.XOpenDisplay.restype = ctypes.c_void_p
    display = x11.XOpenDisplay(None)
    if not display:
        return
    display = ctypes.c_void_p(display)
    SHAPE_INPUT, SHAPE_SET = 2, 0
    shape.XShapeCombineRectangles(display, ctypes.c_ulong(window), SHAPE_INPUT, 0, 0,
                                  ctypes.byref(Rectangle(x, y, width, height)), 1, SHAPE_SET, 0)
    x11.XCloseDisplay(display)


def main() -> int:
    # Wayland windows can't choose their place, so use the X11 way in.
    os.environ["GDK_BACKEND"] = "x11"
    import cairo
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("GdkX11", "3.0")
    from gi.repository import GdkX11  # noqa: F401 - gives windows their X11 number
    from gi.repository import Gdk, GdkPixbuf, GLib, Gtk

    class Hika(Gtk.Window):
        def __init__(self):
            super().__init__(title="Hika")
            # Like the desktop widgets: a dock kept below, on every workspace.
            self.set_decorated(False)
            self.set_resizable(False)
            self.set_accept_focus(False)
            self.set_skip_taskbar_hint(True)
            self.set_skip_pager_hint(True)
            self.set_type_hint(Gdk.WindowTypeHint.DOCK)
            self.set_keep_below(True)
            self.stick()
            self.set_app_paintable(True)
            if visual := self.get_screen().get_rgba_visual():
                self.set_visual(visual)
            self.scale, self.grab, self.moved, self.leaving = 0, None, False, False
            choices = load()
            self.mind = Mind(choices, (0, 0), (0, 0, 1, 1))
            self.resize_him(first=True)
            self.last = time.monotonic()
            self.shown = 0.0
            self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
                            | Gdk.EventMask.BUTTON1_MOTION_MASK)
            self.image = Gtk.Image()
            self.add(self.image)
            self.connect("button-press-event", self.pressed)
            self.connect("motion-notify-event", self.dragged)
            self.connect("button-release-event", self.dropped)
            self.get_screen().connect("monitors-changed", lambda *_: self.resize_him(first=True))
            self.show_all()
            self.put()                                    # the desktop may have placed it elsewhere
            self.let_clicks_through()
            threading.Thread(target=self.listen, daemon=True).start()
            self.tick()

        def floor(self):
            """Where his feet may go: the screen he is on, without the panels."""
            display = Gdk.Display.get_default()
            monitor = display.get_primary_monitor() or display.get_monitor(0)
            spot = self.mind.choices["spot"]
            if spot:
                monitor = display.get_monitor_at_point(*spot)
            a, half = monitor.get_workarea(), BOX[0] * self.scale / 2
            tall = BOX[1] * self.scale
            return a.x + half, a.y + tall, max(1, a.width - 2 * half), max(1, a.height - tall)

        def resize_him(self, first=False):
            self.scale = SIZES[self.mind.choices["size"]]
            wide, tall = round(BOX[0] * self.scale), round(BOX[1] * self.scale)
            self.set_size_request(wide, tall)
            x, y, w, h = self.mind.area = self.floor()
            if first:
                spot = self.mind.choices["spot"] or (x + w - 20, y + h)
                self.mind.x, self.mind.y = spot
            self.mind.x = max(x, min(x + w, self.mind.x))
            self.mind.y = max(y, min(y + h, self.mind.y))
            self.surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, wide, tall)
            self.let_clicks_through()
            self.put()

        def let_clicks_through(self):
            """Clicks beside him go to whatever is behind him."""
            window, s = self.get_window(), self.scale
            if window and self.mind.lesson:
                clickable(window.get_xid(), 0, 0, 0, 0)
            elif window:
                clickable(window.get_xid(), round(95 * s), round(110 * s), round(200 * s), round(395 * s))

        def put(self):
            self.move(round(self.mind.x - FEET[0] * self.scale), round(self.mind.y - FEET[1] * self.scale))

        def listen(self):
            for line in sys.stdin:
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                if isinstance(message, dict):
                    GLib.idle_add(self.hear, message)
            GLib.idle_add(self.leave)

        def hear(self, message):
            size, taught = self.mind.choices["size"], bool(self.mind.lesson)
            self.mind.scale = self.scale
            self.mind.hear(message)
            if taught != bool(self.mind.lesson):
                # In front of the windows only while he teaches, and never in the way of a click.
                self.set_keep_below(taught)
                self.set_keep_above(not taught)
                self.let_clicks_through()
            if self.mind.choices["size"] != size or self.mind.sent_home:
                self.resize_him(first=self.mind.sent_home)
                self.mind.sent_home = False
            return False

        def leave(self):
            self.leaving = True
            self.mind.wave_until = self.mind.time + 1
            return False

        def tick(self):
            now = time.monotonic()
            dt, self.last = min(0.1, now - self.last), now
            self.shown += (-dt / 0.6 if self.leaving else dt / 0.6)
            if self.leaving and self.shown <= 0:
                Gtk.main_quit()
                return False
            self.shown = min(1.0, self.shown)
            before = self.mind.x, self.mind.y
            self.mind.step(dt)
            if (self.mind.x, self.mind.y) != before:
                self.put()
            self.paint()
            # About 60 pictures a second while he moves, 40 while he talks, 25 for his eyes,
            # and 12 while he only breathes.
            mind = self.mind
            moving = mind.goal or mind.lesson or mind.pose.point > 0.02 or mind.pose.walk > 0.02 or abs(mind.pose.face - mind.way) > 0.02 or self.leaving or self.shown < 1
            GLib.timeout_add(max(4, (16 if moving else 25 if mind.busy() else 40 if mind.eyes() else 80) - round((time.monotonic() - now) * 1000)), self.tick)
            return False

        def paint(self):
            c, grown = cairo.Context(self.surface), 1 - (1 - max(0.0, self.shown)) ** 3
            c.set_antialias(cairo.ANTIALIAS_GOOD)
            c.set_operator(cairo.OPERATOR_CLEAR)
            c.paint()
            c.set_operator(cairo.OPERATOR_OVER)
            c.scale(self.scale, self.scale)
            c.translate(*FEET)
            c.scale(0.7 + 0.3 * grown, max(0.01, grown))  # pops up out of the ground
            drawing.draw(c, self.mind.pose)
            self.surface.flush()
            s = self.surface
            dots = bytearray(s.get_data())                # GTK keeps red and blue the other way round
            dots[0::4], dots[2::4] = dots[2::4], dots[0::4]
            self.image.set_from_pixbuf(GdkPixbuf.Pixbuf.new_from_bytes(
                GLib.Bytes.new(bytes(dots)), GdkPixbuf.Colorspace.RGB, True, 8,
                s.get_width(), s.get_height(), s.get_stride()))

        def pressed(self, _, event):
            if event.button == 1:
                self.grab, self.moved = (event.x_root - self.mind.x, event.y_root - self.mind.y), False
                self.mind.held, self.mind.goal = True, None

        def dragged(self, _, event):
            if self.grab:
                x, y = event.x_root - self.grab[0], event.y_root - self.grab[1]
                self.moved = self.moved or abs(x - self.mind.x) + abs(y - self.mind.y) > 4
                if self.moved:
                    self.mind.x, self.mind.y, self.mind.goal = x, y, None
                    self.put()

        def dropped(self, _, event):
            if not self.grab:
                return
            self.grab = None
            self.mind.held = False
            if self.moved:
                self.mind.choices["spot"] = [int(self.mind.x), int(self.mind.y)]
                self.resize_him()                         # back inside the screen if needed
                save({"spot": [int(self.mind.x), int(self.mind.y)]})
            else:
                self.mind.annoy()                         # a click on her: she gets annoyed

    Hika()
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
