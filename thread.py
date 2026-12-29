#!/usr/bin/env python3
"""Thread: a small notch at the top of the screen with music, Bluetooth, battery
and reminders.

Works on its own (python3 thread.py) or from Hika. A second start only passes
its request to the one already running:
  --toggle  open or close it      --quiet  start without opening
  --quit    stop it               --no-key do not ask for a shortcut
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import alerts
import bluetooth
import media
import reminders
import stats
import watch

APP_ID = "local.jarvis.Thread"
KEY = "LOGO+t"             # suggested only; the desktop asks and lets the person change it
SETTINGS = Path.home() / ".local/share/jarvis/thread.json"
MENU_ENTRY = Path.home() / f".local/share/applications/{APP_ID}.desktop"
LOGIN_ENTRY = Path.home() / f".config/autostart/{APP_ID}.desktop"
SOUND = "/usr/share/sounds/freedesktop/stereo/alarm-clock-elapsed.oga"
RINGS = 6                  # the alarm sound repeats this often, then stays quiet
MISSED = 120               # seconds late before a reminder counts as missed
WIDTH = 392
PEEK = 3.5                 # seconds a change stays on screen
UNUSED = 10                # closes after this long if the mouse never comes near
LEFT = 1.2                 # closes this long after the mouse leaves
LOW = 15                   # battery percent worth a warning

STYLE = b"""
window { background: transparent; }
.notch { background: #0b0d13; color: #eef0f6; border-radius: 0 0 24px 24px; padding: 14px 18px 16px; }
.notch.small { border-radius: 0 0 16px 16px; padding: 5px 16px 7px; }
.time { font-size: 19px; font-weight: 600; }
.soft { color: #a7aec1; font-size: 13px; }
.title { font-weight: 600; font-size: 15px; }
.notch button { background: rgba(255,255,255,.10); color: #eef0f6; border: 1px solid rgba(255,255,255,.16);
  border-radius: 11px; box-shadow: none; text-shadow: none; padding: 5px 11px; min-height: 22px; }
.notch button:hover { background: rgba(255,255,255,.19); }
.notch button:disabled { color: #8b92a5; }
.notch progressbar trough, .notch progressbar progress { min-height: 4px; border: 0; border-radius: 4px; }
.notch progressbar trough { background: rgba(255,255,255,.16); }
.notch progressbar progress { background: #7cc7ee; }
.notch checkbutton { color: #eef0f6; }
.low { color: #ffaaa0; }
.alert { font-size: 19px; font-weight: 600; }
.notch button.main { background: #7cc7ee; color: #0b0d13; border-color: transparent; font-weight: 600; }
.notch button.main:hover { background: #9ad6f5; }
"""


def running() -> bool:
    try:
        from gi.repository import Gio, GLib
        return Gio.bus_get_sync(Gio.BusType.SESSION, None).call_sync(
            "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
            "NameHasOwner", GLib.Variant("(s)", (APP_ID,)), None,
            Gio.DBusCallFlags.NONE, 1500, None).unpack()[0]
    except Exception:
        return False


def launch(what: str) -> bool:
    """Used by Hika. Thread is its own program, so it outlives Hika.
    False when it stopped with a problem straight away."""
    program = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), what],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        return program.wait(1.5) == 0      # it passed the request on, or failed
    except subprocess.TimeoutExpired:
        return True                        # still running, as it should be


def wake() -> bool:
    """Make sure Thread is running, without opening it."""
    return available() and (running() or launch("--quiet"))


def ring() -> subprocess.Popen | None:
    for player in ("pw-play", "paplay"):
        if shutil.which(player) and os.path.exists(SOUND):
            return subprocess.Popen([player, SOUND], stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return None


def tell_watch(item: dict, wanted=lambda: True, buzz=True) -> bool:
    """Put a message on the watch. Retries while it is still wanted."""
    import actions                         # here, because actions imports this file
    if actions.permissions()["watch"] != "allow":      # nobody is there to answer "ask"
        return False
    for pause in (10, 20, 0):
        if not wanted():
            return False
        try:
            with watch.Watch() as w:
                w.notify("Hika", item["text"] or "Time is up", buzz)
            return True
        except (watch.WatchError, OSError):
            time.sleep(pause)
    return False


def start_at_login(on: bool) -> None:
    if on:
        LOGIN_ENTRY.parent.mkdir(parents=True, exist_ok=True)
        LOGIN_ENTRY.write_text(menu_text("--quiet"))
    else:
        LOGIN_ENTRY.unlink(missing_ok=True)


def menu_text(option="") -> str:
    here = Path(__file__).resolve()
    return ("[Desktop Entry]\nType=Application\nName=Thread\n"
            "Comment=Music, Bluetooth, battery and reminders at the top of the screen\n"
            f'Icon={here.parent / "icon.svg"}\n'
            + f'Exec=/usr/bin/python3 "{here}" {option}'.rstrip()
            + "\nCategories=Utility;\nTerminal=false\n")


def add_menu_entry() -> None:
    """The desktop needs this file to know who is asking for a shortcut."""
    text = menu_text()
    if not MENU_ENTRY.exists() or MENU_ENTRY.read_text() != text:
        MENU_ENTRY.parent.mkdir(parents=True, exist_ok=True)
        MENU_ENTRY.write_text(text)


def news(before: dict | None, now: dict) -> str:
    """The one change worth showing for a moment, or ''."""
    if before is None:
        return ""
    old, new = before["battery"], now["battery"]
    if new is not None and old is not None and old > LOW >= new and now["power"] != "Charging":
        return f"Battery is low, {new}%"
    was = {d["path"]: d["connected"] for d in before["devices"]}
    for d in now["devices"]:
        if d["connected"] != was.get(d["path"], False):
            level = f", {d['battery']}%" if d["battery"] is not None and d["connected"] else ""
            return f"{d['name']} {'connected' if d['connected'] else 'disconnected'}{level}"
    if "Charging" in (before["power"], now["power"]) and before["power"] != now["power"]:
        return f"Charging, {new}%" if now["power"] == "Charging" else f"On battery, {new}%" \
            if now["power"] == "Discharging" else ""
    song = now["song"]
    if song.get("playing") and song["title"] != before["song"].get("title"):
        return " by ".join(x for x in (song["title"], song["artist"]) if x)
    return ""


def watch_news(before: dict | None, now: dict) -> str:
    """News for the watch: no songs, and never its own connecting, which would go round in circles."""
    def trim(state):
        return state | {"song": {}, "devices": [d for d in state["devices"] if d["path"] != watch.DEV]}
    return news(before and trim(before), trim(now))


def short(text: str, longest=48) -> str:
    return text if len(text) <= longest else text[:longest - 1].rstrip() + "…"


def available() -> bool:
    """Needs a Linux desktop that can place a window at the top of the screen."""
    return bool(sys.platform == "linux" and os.environ.get("DISPLAY"))


def snapshot() -> dict:
    numbers = stats.read()
    return {"song": media.now_playing(), "devices": bluetooth.devices(),
            "battery": numbers["battery"], "power": numbers["battery_text"]}


def cover_picture(song: dict) -> bytes:
    address = song.get("art", "")
    if address.startswith("https://"):
        try:
            with urllib.request.urlopen(address, timeout=5) as r:
                return r.read(5_000_000)
        except (OSError, ValueError):
            return b""
    return media.cover()[0]


def main() -> int:
    # Wayland windows can't choose their place, so use the X11 way in.
    os.environ["GDK_BACKEND"] = "x11"
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango

    def clock(seconds: int) -> str:
        return f"{seconds // 60}:{seconds % 60:02d}"

    class Notch(Gtk.Window):
        def __init__(self, app):
            super().__init__(type=Gtk.WindowType.POPUP)
            self.app, self.mode, self.message = app, "hidden", ""
            self.state = None
            self.timer = 0
            self.art_for = None
            self.asleep = threading.Event()       # set to refresh at once
            self.device_rows = []
            self.prefs = {"always": False, "peek": True, "key": False}
            self.alarm = None          # the reminder on screen now
            self.sound, self.rings = None, 0
            self.reminder_rows, self.reminder_times = None, []
            try:
                self.prefs |= {k: bool(v) for k, v in json.loads(SETTINGS.read_text()).items()
                               if k in self.prefs}
            except (OSError, ValueError, AttributeError):
                pass
            self.set_title("Thread")
            self.set_app_paintable(True)
            if visual := self.get_screen().get_rgba_visual():
                self.set_visual(visual)
            css = Gtk.CssProvider()
            css.load_from_data(STYLE)
            Gtk.StyleContext.add_provider_for_screen(self.get_screen(), css, 800)
            self.coming = []
            self.build()
            self.connect("size-allocate", lambda *_: self.place())
            self.get_screen().connect("monitors-changed", lambda *_: self.place())
            self.connect("enter-notify-event", self.mouse_came)
            self.connect("leave-notify-event", self.mouse_left)
            threading.Thread(target=self.watch, daemon=True).start()
            self.check_reminders()
            GLib.timeout_add_seconds(1, self.tick)
            self.alerts = alerts.Alerts()
            self.alerts.start()

        # ---- layout ----
        def label(self, style=""):
            label = Gtk.Label(xalign=0)
            label.set_ellipsize(Pango.EllipsizeMode.END)
            if style:
                label.get_style_context().add_class(style)
            return label

        def button(self, name, action, icon=""):
            button = Gtk.Button()
            if icon:
                button.set_image(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON))
                button.set_tooltip_text(name)
                button.get_accessible().set_name(name)
            else:
                button.set_label(name)
            button.connect("clicked", action)
            return button

        def build(self):
            row = lambda gap=10: Gtk.Box(spacing=gap)
            self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            self.box.get_style_context().add_class("notch")
            self.add(self.box)

            self.small = Gtk.Label()
            self.small.set_halign(Gtk.Align.CENTER)
            self.box.pack_start(self.small, False, False, 0)

            self.alert = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            self.alert.set_size_request(WIDTH, -1)
            self.alert_text, self.alert_when = self.label("alert"), self.label("soft")
            self.alert_text.set_ellipsize(Pango.EllipsizeMode.NONE)
            self.alert_text.set_line_wrap(True)
            self.alert_text.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
            self.alert_text.set_max_width_chars(34)
            choices = row(8)
            done = self.button("Done", lambda _: self.finish())
            done.get_style_context().add_class("main")
            choices.pack_end(done, False, False, 0)
            choices.pack_end(self.button("Snooze 5 minutes", lambda _: self.finish(300)), False, False, 0)
            choices.pack_start(self.alert_when, True, True, 0)
            self.alert.pack_start(self.alert_text, False, False, 0)
            self.alert.pack_start(choices, False, False, 0)
            self.box.pack_start(self.alert, False, False, 0)

            self.big = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
            self.big.set_size_request(WIDTH, -1)
            self.box.pack_start(self.big, False, False, 0)

            top = row()
            self.time, self.date, self.power = self.label("time"), self.label("soft"), self.label("soft")
            top.pack_start(self.time, False, False, 0)
            top.pack_start(self.date, False, False, 0)
            top.pack_end(self.power, False, False, 0)
            self.big.pack_start(top, False, False, 0)

            music = row(14)
            self.art = Gtk.Image()
            self.art.set_size_request(76, 76)
            music.pack_start(self.art, False, False, 0)
            words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            self.title, self.artist = self.label("title"), self.label("soft")
            self.bar = Gtk.ProgressBar()
            self.when = self.label("soft")
            keys = row(6)
            self.play = self.button("Play or pause", lambda _: self.media("PlayPause"),
                                    "media-playback-start-symbolic")
            self.keys = [self.button("Previous", lambda _: self.media("Previous"),
                                     "media-skip-backward-symbolic"), self.play,
                         self.button("Next", lambda _: self.media("Next"),
                                     "media-skip-forward-symbolic")]
            for key in self.keys:
                keys.pack_start(key, False, False, 0)
            keys.pack_end(self.when, False, False, 0)
            for part in (self.title, self.artist, self.bar, keys):
                words.pack_start(part, False, False, 2 if part is self.bar else 0)
            music.pack_start(words, True, True, 0)
            self.big.pack_start(music, False, False, 0)

            self.reminders = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            self.big.pack_start(self.reminders, False, False, 0)

            self.devices = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            self.big.pack_start(self.devices, False, False, 0)

            self.options = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            for key, text in (("always", "Keep a small notch on screen"),
                              ("peek", "Show changes for a moment"),
                              ("login", "Start when I log in, so reminders are never missed")):
                check = Gtk.CheckButton(label=text, active=LOGIN_ENTRY.exists() if key == "login"
                                        else self.prefs[key])
                check.connect("toggled", self.set_pref, key)
                self.options.pack_start(check, False, False, 0)
            self.options.set_no_show_all(True)
            bottom = row(8)
            self.key_note = self.label("soft")
            bottom.pack_start(self.key_note, True, True, 0)
            self.quit_button = self.button("Quit", self.leave)
            bottom.pack_end(self.quit_button, False, False, 0)
            bottom.pack_end(self.button("Options", self.show_options), False, False, 0)
            self.big.pack_start(self.options, False, False, 0)
            self.big.pack_start(bottom, False, False, 0)
            self.box.show_all()

        def place(self):
            screen = Gdk.Display.get_default()
            monitor = screen.get_primary_monitor() or screen.get_monitor(0)
            area, size = monitor.get_geometry(), self.get_allocation()
            spot = (area.x + (area.width - size.width) // 2, area.y)
            if self.get_position() != spot:
                self.move(*spot)

        # ---- opening and closing ----
        def go(self, mode, seconds=0):
            """mode: open, peek, small, hidden, or alarm, which waits for an answer."""
            if self.alarm and mode != "alarm":
                return
            if self.timer:
                GLib.source_remove(self.timer)
                self.timer = 0
            if mode == "hidden" and self.prefs["always"]:
                mode = "small"
            self.mode = mode
            if mode == "hidden":
                self.hide()
                return
            style = self.box.get_style_context()
            large = mode in ("open", "alarm")
            (style.remove_class if large else style.add_class)("small")
            self.big.set_visible(mode == "open")
            self.alert.set_visible(mode == "alarm")
            self.small.set_visible(not large)
            if mode != "open":
                self.options.hide()
            self.fill()
            self.resize(1, 1)          # shrink to fit; size-allocate then centres it
            self.show()
            if seconds:
                self.close_in(seconds)

        def close_in(self, seconds):
            if self.timer:
                GLib.source_remove(self.timer)

            def close():
                self.timer = 0
                self.go("hidden")
                return False
            self.timer = GLib.timeout_add(int(seconds * 1000), close)

        def toggle(self):
            if self.alarm:
                self.finish()
            elif self.mode == "open":
                self.go("hidden")
            else:
                self.open()

        def open(self):
            self.asleep.set()
            self.quit_button.set_label("Quit")
            self.go("open", UNUSED)

        def mouse_came(self, _, event):
            if self.mode == "open" and self.timer:
                GLib.source_remove(self.timer)
                self.timer = 0
            elif self.mode in ("small", "peek") and event.detail != Gdk.NotifyType.INFERIOR:
                self.open()

        def mouse_left(self, _, event):
            if self.mode == "open" and event.detail != Gdk.NotifyType.INFERIOR:
                self.close_in(LEFT)

        def show_options(self, _):
            self.options.set_visible(not self.options.get_visible())
            for child in self.options.get_children():
                child.show()
            self.resize(1, 1)

        def set_pref(self, check, key):
            try:
                if key == "login":
                    start_at_login(check.get_active())
                    return
                self.prefs[key] = check if check is True else check.get_active()
                SETTINGS.parent.mkdir(parents=True, exist_ok=True)
                SETTINGS.write_text(json.dumps(self.prefs))
            except OSError:
                pass               # still works until Thread is restarted

        # ---- reminders ----
        def check_reminders(self):
            """Every second: is something due, and is the list still right?"""
            now, items = time.time(), reminders.load()
            if self.alarm and self.alarm["id"] not in {i["id"] for i in items if i["due"] <= now}:
                self.finish(told=False)          # cancelled from Hika
            if not self.alarm and items and items[0]["due"] <= now:
                self.show_alarm(items[0], now)
            elif self.alarm and self.rings and (not self.sound or self.sound.poll() is not None):
                self.rings -= 1
                self.sound = ring()
            self.coming = [i for i in items if i["due"] > now]

        def show_alarm(self, item, now):
            self.alarm = item
            late = now - item["due"] > MISSED
            self.rings = 0 if late else RINGS - 1
            self.sound = ring()
            if not late:
                threading.Thread(target=tell_watch, daemon=True, args=(
                    item, lambda: bool(self.alarm) and self.alarm["id"] == item["id"])).start()
            self.alert_text.set_text(item["text"])
            self.alert_when.set_text(("Missed " if late else "") + (
                "Time is up" if item["kind"] == "timer" and not late
                else reminders.when_text(item["due"], now).removeprefix("" if late else "at ")))
            self.go("alarm")

        def finish(self, snooze=0, told=True):
            item, self.alarm, self.rings = self.alarm, None, 0
            if self.sound and self.sound.poll() is None:
                self.sound.terminate()
            if item and told:
                reminders.snooze(item["id"], snooze) if snooze else reminders.finish(item["id"])
            self.go("hidden")

        def show_reminders(self):
            now, items = time.time(), self.coming[:4]
            wanted = [(i["id"], i["due"]) for i in items]
            if wanted != self.reminder_rows:
                self.reminder_rows, self.reminder_times = wanted, []
                for old in self.reminders.get_children():
                    old.destroy()
                for item in items:
                    line, name, when = Gtk.Box(spacing=10), self.label(), self.label("soft")
                    name.set_text(item["text"])
                    line.pack_start(Gtk.Image.new_from_icon_name("alarm-symbolic", Gtk.IconSize.BUTTON),
                                    False, False, 0)
                    line.pack_start(name, True, True, 0)
                    line.pack_end(self.button("Cancel", lambda _, k=item["id"]: self.cancel(k)),
                                  False, False, 0)
                    line.pack_end(when, False, False, 0)
                    self.reminders.pack_start(line, False, False, 0)
                    self.reminder_times.append(when)
                self.reminders.show_all()
                self.reminders.set_visible(bool(items))
                self.resize(1, 1)
            for item, when in zip(items, self.reminder_times):
                when.set_text(reminders.row_text(item, now))

        def cancel(self, key):
            reminders.remove({key})
            self.check_reminders()
            self.fill()

        def leave(self, button):
            n = len(self.coming)
            if n and button.get_label() == "Quit":
                button.set_label("Quit anyway")
                self.key_note.set_text(f"{n} reminder{'s' * (n > 1)} won't show")
            else:
                self.app.quit()

        # ---- what is shown ----
        def watch(self):
            """Background thread: looks for changes, slower while closed."""
            while True:
                state = snapshot()
                key = (state["song"].get("title"), state["song"].get("art"))
                if self.mode == "open" and key != self.art_for:
                    self.art_for = key
                    GLib.idle_add(self.show_art, cover_picture(state["song"]))
                GLib.idle_add(self.update, state)
                self.asleep.wait(1 if self.mode == "open" else 3)
                self.asleep.clear()

        def update(self, state):
            change, told = news(self.state, state), watch_news(self.state, state)
            self.state = state
            if told:
                threading.Thread(target=tell_watch, daemon=True, args=({"text": told},),
                                 kwargs={"buzz": told.startswith("Battery is low")}).start()
            if change and self.prefs["peek"] and self.mode != "open" and not self.alarm:
                self.message = change
                self.go("peek", PEEK)
            elif self.mode != "hidden":
                self.fill()
            return False

        def tick(self):
            self.check_reminders()
            if self.mode in ("open", "small"):
                self.fill()
            return True

        def fill(self):
            now = time.localtime()
            hour = time.strftime("%I:%M %p", now).lstrip("0")
            state = self.state or {"song": {}, "devices": [], "battery": None, "power": ""}
            song = state["song"]
            if self.mode == "peek":
                self.small.set_text(short(self.message))
            elif self.mode == "small":
                timer = next((i for i in self.coming if i["kind"] == "timer"), None)
                self.small.set_text(hour + f"   {reminders.left_text(timer['due'], time.time())}"
                                    if timer else hour + ("   " + short(song["title"]) if song.get("playing") else ""))
            if self.mode != "open":
                return
            self.time.set_text(hour)
            self.date.set_text(time.strftime("%A, ", now) + str(now.tm_mday) + time.strftime(" %B", now))
            level = state["battery"]
            self.power.set_text("" if level is None else
                                f"Charging, {level}%" if state["power"] == "Charging" else f"Battery {level}%")
            style = self.power.get_style_context()
            low = level is not None and level <= LOW and state["power"] != "Charging"
            (style.add_class if low else style.remove_class)("low")
            self.title.set_text(song.get("title") or "Nothing playing")
            self.artist.set_text(", ".join(x for x in (song.get("artist"), song.get("app")) if x)
                                 or "Play something in any app")
            length = song.get("length") or 0
            self.bar.set_visible(bool(length))
            self.when.set_text(f"{clock(song['position'])} of {clock(length)}" if length else "")
            if length:
                self.bar.set_fraction(min(1, song["position"] / length))
            for key in self.keys:
                key.set_sensitive(bool(song))
            self.play.get_image().set_from_icon_name(
                "media-playback-pause-symbolic" if song.get("playing")
                else "media-playback-start-symbolic", Gtk.IconSize.BUTTON)
            if self.quit_button.get_label() == "Quit":
                self.key_note.set_text(self.app.key_text)
            self.show_reminders()
            self.show_devices(state["devices"][:4])

        def show_devices(self, devices):
            wanted = [tuple(d.values()) for d in devices]
            if wanted == self.device_rows:
                return
            self.device_rows = wanted
            for old in self.devices.get_children():
                old.destroy()
            for d in devices:
                line = Gtk.Box(spacing=10)
                line.pack_start(Gtk.Image.new_from_icon_name(d["icon"] + "-symbolic",
                                                             Gtk.IconSize.BUTTON), False, False, 0)
                name, detail = self.label(), self.label("soft")
                name.set_text(d["name"])
                detail.set_text("" if not d["connected"] else "Connected" if d["battery"] is None
                                else f"Connected, {d['battery']}%")
                line.pack_start(name, False, False, 0)
                line.pack_start(detail, True, True, 0)
                line.pack_end(self.button("Disconnect" if d["connected"] else "Connect",
                                          lambda b, d=d: self.connect_device(b, d)), False, False, 0)
                self.devices.pack_start(line, False, False, 0)
            self.devices.show_all()
            self.resize(1, 1)

        def show_art(self, data):
            picture = None
            if data:
                try:
                    loader = GdkPixbuf.PixbufLoader()
                    loader.write(data)
                    loader.close()
                    full = loader.get_pixbuf()
                    side = min(full.get_width(), full.get_height())
                    picture = full.new_subpixbuf(
                        (full.get_width() - side) // 2, (full.get_height() - side) // 2,
                        side, side).scale_simple(76, 76, GdkPixbuf.InterpType.BILINEAR)
                except GLib.Error:
                    pass           # not a picture this computer can show
            if picture:
                self.art.set_from_pixbuf(picture)
            else:
                self.art.set_from_icon_name("audio-x-generic-symbolic", Gtk.IconSize.DIALOG)
            return False

        # ---- buttons ----
        def media(self, what):
            def work():
                media.command(what)
                time.sleep(0.4)
                self.asleep.set()
            threading.Thread(target=work, daemon=True).start()

        def connect_device(self, button, device):
            button.set_sensitive(False)
            button.set_label("Working")

            def failed():
                self.device_rows = []        # draw the row again
                self.message = f"{device['name']} did not answer. Is it switched on?"
                if not self.alarm:
                    self.go("peek", PEEK)
                return False

            def work():
                if not bluetooth.connect(device["path"], not device["connected"]):
                    GLib.idle_add(failed)
                self.asleep.set()
            threading.Thread(target=work, daemon=True).start()

    class Thread(Gtk.Application):
        def __init__(self):
            super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
            self.notch, self.key_text, self.keyed = None, "", False

        def do_command_line(self, line):
            words = line.get_arguments()[1:]
            if "--quit" in words:
                self.quit()
                return 0
            fresh = self.notch is None
            if fresh:
                self.notch = Notch(self)
                self.hold()
            # Ask about the key when the person opens Thread, not when a
            # reminder started it quietly. After that, always connect it.
            quiet = "--quiet" in words
            if "--no-key" not in words and not self.keyed and (self.notch.prefs["key"] or not quiet):
                self.keyed = True
                self.notch.set_pref(True, "key")
                self.ask_for_key()
            if quiet:
                if fresh:
                    self.notch.go("hidden")
            elif "--toggle" in words and not fresh:
                self.notch.toggle()
            else:
                self.notch.open()
            return 0

        # The desktop asks the person about the shortcut the first time.
        def ask_for_key(self):
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            portal, path = "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop"
            shortcuts = "org.freedesktop.portal.GlobalShortcuts"
            me = bus.get_unique_name()[1:].replace(".", "_")
            V, nothing = GLib.Variant, Gio.DBusCallFlags.NONE

            def problem(_=None):
                self.key_text = "No key set"

            def request(method, kinds, before, options, then):
                token = f"thread{method}{os.getpid()}"

                def answered(*a):
                    bus.signal_unsubscribe(number)
                    code, result = a[5].unpack()
                    problem() if code else then(result)
                number = bus.signal_subscribe(
                    portal, "org.freedesktop.portal.Request", "Response",
                    f"{path}/request/{me}/{token}", None, Gio.DBusSignalFlags.NONE, answered)

                def sent(source, result):
                    try:
                        source.call_finish(result)
                    except GLib.Error:
                        problem()
                bus.call(portal, path, shortcuts, method,
                         V(f"({kinds}a{{sv}})", (*before, options | {"handle_token": V("s", token)})),
                         None, nothing, 5000, None, sent)

            def named(keys):
                found = [v.get("trigger_description", "") for name, v in keys if name == "toggle"]
                self.key_text = found[0] if found and found[0] else "No key set"
                if self.notch.mode == "open":
                    self.notch.fill()

            def created(result):
                session = result["session_handle"]
                bus.signal_subscribe(portal, shortcuts, "Activated", path, None,
                                     Gio.DBusSignalFlags.NONE,
                                     lambda *a: a[5].unpack()[:2] == (session, "toggle")
                                     and self.notch.toggle())
                bus.signal_subscribe(portal, shortcuts, "ShortcutsChanged", path, None,
                                     Gio.DBusSignalFlags.NONE,
                                     lambda *a: named(a[5].unpack()[1]))
                request("BindShortcuts", "oa(sa{sv})s", (session, [("toggle", {
                    "description": V("s", "Open or close Thread"),
                    "preferred_trigger": V("s", KEY)})], ""), {},
                    lambda result: named(result.get("shortcuts", [])))

            def registered(source, result):
                try:
                    source.call_finish(result)
                except GLib.Error:
                    pass           # older desktops have no such step
                request("CreateSession", "", (), {
                    "session_handle_token": V("s", f"thread{os.getpid()}")}, created)
            bus.call(portal, path, "org.freedesktop.host.portal.Registry", "Register",
                     V("(sa{sv})", (APP_ID, {})), None, nothing, 5000, None, registered)

    add_menu_entry()
    return Thread().run(sys.argv)


def guarded() -> int:
    """Run Thread and start it again if it crashes, so no reminder is lost."""
    crashes = 0
    while True:
        started = time.monotonic()
        child = os.fork()
        if not child:
            signal.signal(signal.SIGTERM, signal.SIG_DFL)
            return main()
        signal.signal(signal.SIGTERM, lambda *_: os.kill(child, signal.SIGTERM))
        code = os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])
        crashed = -code in (signal.SIGABRT, signal.SIGSEGV, signal.SIGBUS, signal.SIGTRAP)
        crashes = crashes + 1 if time.monotonic() - started < 60 else 1
        if not crashed or crashes > 3:
            return code if code >= 0 else 1
        time.sleep(2)
        sys.argv = [sys.argv[0], "--quiet", *(a for a in sys.argv if a == "--no-key")]


if __name__ == "__main__":
    sys.exit(guarded())
