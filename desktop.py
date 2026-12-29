#!/usr/bin/env python3
"""Widgets on the desktop itself, behind every window: clock, weather, this
computer, music, to-do and reminders. Drag one to move it.

Hika chooses what is shown (Settings, Widgets) and saves it in one file. This
program follows that file, so the widgets stay when Hika is closed. It ends by
itself when no widget is left.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import media
import reminders
import stats

APP_ID = "local.jarvis.Desktop"
FILE = Path.home() / ".local/share/jarvis/desktop.json"
LOGIN_ENTRY = Path.home() / f".config/autostart/{APP_ID}.desktop"
WIDGETS = {"clock": "Clock", "weather": "Weather", "stats": "This computer",
           "music": "Now playing", "todos": "To-do", "reminders": "Reminders"}
SIZES = {"small": 0.85, "normal": 1.0, "large": 1.25}
LOOK = {"page": "#0f1320", "text": "#eceef5", "muted": "#a7aec1", "accent": "#7cc7ee"}
MOST_TODOS = 100
WEATHER_EVERY = 30 * 60
SKY = [(0, "Clear"), (2, "Partly cloudy"), (3, "Cloudy"), (48, "Foggy"), (57, "Drizzle"),
       (67, "Rain"), (77, "Snow"), (82, "Showers"), (86, "Snow showers"), (99, "Thunderstorms")]


# ---- what is saved ----
def load() -> dict:
    """The saved choices, with anything unknown or damaged left out."""
    try:
        raw = json.loads(FILE.read_text())
    except (OSError, ValueError):
        raw = {}
    return clean(raw if isinstance(raw, dict) else {})


def clean(raw: dict) -> dict:
    listed = lambda key: raw[key] if isinstance(raw.get(key), list) else []
    table = lambda key: raw[key] if isinstance(raw.get(key), dict) else {}
    number = lambda n: isinstance(n, (int, float)) and not isinstance(n, bool) and abs(n) < 100_000
    look = {k: v for k, v in table("look").items()
            if k in LOOK and isinstance(v, str) and re.fullmatch(r"#[0-9a-f]{6}", v)}
    city = table("city")
    good_city = (isinstance(city.get("name"), str) and number(city.get("lat"))
                 and number(city.get("lon")))
    todos = [t.strip()[:120] for t in listed("todos") if isinstance(t, str) and t.strip()]
    return {
        "widgets": [w for w in WIDGETS if w in listed("widgets")],
        "size": raw.get("size") if raw.get("size") in list(SIZES) else "normal",
        "look": LOOK | look,
        "city": {"name": city["name"][:80], "lat": float(city["lat"]),
                 "lon": float(city["lon"])} if good_city else None,
        "places": {k: [int(v[0]), int(v[1])] for k, v in table("places").items()
                   if k in WIDGETS and isinstance(v, list) and len(v) == 2 and all(map(number, v))},
        # None until Hika has handed over its list for the first time.
        "todos": list(dict.fromkeys(todos))[:MOST_TODOS] if "todos" in raw
                 and raw["todos"] is not None else None,
    }


def change(edit) -> dict:
    """edit(saved) changes the choices in place, safely while both programs run."""
    FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(FILE.with_suffix(".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        saved = load()
        edit(saved)
        saved = clean(saved)
        new = FILE.with_suffix(".new")
        new.write_text(json.dumps(saved))
        os.replace(new, FILE)
    return saved


def set_choices(body: dict) -> dict:
    """What the Settings page sends. Only the parts it names are changed."""
    def edit(saved):
        saved.update({k: body[k] for k in ("widgets", "size", "look", "city") if k in body})
        if body.get("tidy"):
            saved["places"] = {}
    saved = change(edit)
    if isinstance(body.get("login"), bool):
        start_at_login(body["login"])
    if saved["widgets"] and not running():
        launch()
    return state(saved)


def state(saved: dict | None = None) -> dict:
    saved = saved or load()
    return {"widgets": saved["widgets"], "size": saved["size"], "login": LOGIN_ENTRY.exists(),
            "names": WIDGETS}


def change_todos(body: dict) -> list[str]:
    def edit(saved):
        have = saved["todos"]
        if have is None:                      # the list Hika kept until now
            have = body["start"] if isinstance(body.get("start"), list) else []
        if isinstance(body.get("remove"), str):
            have = [t for t in have if t != body["remove"]]
        if isinstance(body.get("add"), str):
            have = [*have, body["add"]]
        saved["todos"] = have
    return change(edit)["todos"]


# ---- starting it ----
def available() -> bool:
    """Needs GTK and an X11 or Xwayland screen; Wayland alone gives no fixed places."""
    if not sys.platform.startswith("linux") or not os.environ.get("DISPLAY"):
        return False
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        return True
    except (ImportError, ValueError):
        return False


def running() -> bool:
    try:
        from gi.repository import Gio, GLib
        return Gio.bus_get_sync(Gio.BusType.SESSION, None).call_sync(
            "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
            "NameHasOwner", GLib.Variant("(s)", (APP_ID,)), None,
            Gio.DBusCallFlags.NONE, 1500, None).unpack()[0]
    except Exception:
        return False


def launch() -> None:
    subprocess.Popen([sys.executable, str(Path(__file__).resolve())],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


def start_at_login(on: bool) -> None:
    if not on:
        LOGIN_ENTRY.unlink(missing_ok=True)
        return
    here = Path(__file__).resolve()
    LOGIN_ENTRY.parent.mkdir(parents=True, exist_ok=True)
    LOGIN_ENTRY.write_text(
        "[Desktop Entry]\nType=Application\nName=Hika desktop widgets\n"
        f'Icon={here.parent / "icon.svg"}\nExec=/usr/bin/python3 "{here}"\nTerminal=false\n')


# ---- what is shown ----
def weather_text(city: dict) -> tuple[str, str]:
    """("23°", "Cloudy in Pune"). Only the place is sent."""
    url = ("https://api.open-meteo.com/v1/forecast?current=temperature_2m,weather_code"
           f"&timezone=auto&latitude={city['lat']:.2f}&longitude={city['lon']:.2f}")
    with urllib.request.urlopen(url, timeout=8) as r:
        now = json.load(r)["current"]
    sky = next((name for code, name in SKY if now["weather_code"] <= code), "")
    return f"{round(now['temperature_2m'])}°", f"{sky} in {city['name']}".strip()


def style(look: dict, scale: float) -> bytes:
    size = lambda px: f"{px * scale:.1f}px"
    return f"""
window {{ background: transparent; }}
.card {{ background: alpha({look['page']}, .88); color: {look['text']}; border-radius: {size(22)};
  border: 1px solid alpha({look['text']}, .14); padding: {size(15)} {size(18)}; font-size: {size(14)}; }}
.big {{ font-size: {size(44)}; font-weight: 300; }}
.title {{ font-weight: 600; font-size: {size(15)}; }}
.soft {{ color: {look['muted']}; font-size: {size(13)}; }}
.head {{ color: {look['accent']}; font-weight: 600; font-size: {size(13)}; }}
.card button {{ background: alpha({look['text']}, .10); color: {look['text']}; box-shadow: none; text-shadow: none;
  border: 1px solid alpha({look['text']}, .16); border-radius: {size(11)}; padding: {size(5)} {size(11)}; }}
.card button:hover {{ background: alpha({look['text']}, .2); }}
.card checkbutton {{ color: {look['text']}; }}
.card progressbar trough, .card progressbar progress {{ min-height: 4px; border: 0; border-radius: 4px; }}
.card progressbar trough {{ background: alpha({look['text']}, .16); }}
.card progressbar progress {{ background: {look['accent']}; }}
""".encode()


def main() -> int:
    # Wayland windows can't choose their place, so use the X11 way in.
    os.environ["GDK_BACKEND"] = "x11"
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, Gio, GLib, Gtk, Pango

    def text(kind="", lines=1):
        label = Gtk.Label(xalign=0)
        label.set_ellipsize(Pango.EllipsizeMode.END)
        if lines > 1:
            label.set_line_wrap(True)
            label.set_lines(lines)
        label.set_max_width_chars(24)           # long text wraps or shortens, never widens
        if kind:
            label.get_style_context().add_class(kind)
        return label

    class Widget(Gtk.Window):
        """One card. It sits behind every window and on every workspace."""

        def __init__(self, app, key, number):
            super().__init__(title=f"Hika {WIDGETS[key]}")
            self.app, self.key, self.number, self.grab = app, key, number, None
            self.shown = None
            self.set_decorated(False)
            self.set_resizable(False)
            self.set_accept_focus(False)
            self.set_skip_taskbar_hint(True)
            self.set_skip_pager_hint(True)
            # A dock kept below: "show desktop" leaves it alone and Alt+Tab skips it.
            self.set_type_hint(Gdk.WindowTypeHint.DOCK)
            self.set_keep_below(True)
            self.stick()
            self.set_app_paintable(True)
            if visual := self.get_screen().get_rgba_visual():
                self.set_visual(visual)
            self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
                            | Gdk.EventMask.BUTTON1_MOTION_MASK)
            self.connect("button-press-event", self.pressed)
            self.connect("motion-notify-event", self.dragged)
            self.connect("button-release-event", self.dropped)
            self.card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
            self.card.get_style_context().add_class("card")
            self.add(self.card)
            getattr(self, "build_" + key)()
            self.resize_card()
            self.card.show_all()
            self.fill()
            self.set_opacity(0)
            self.place()
            self.show()
            self.place()
            self.born = time.monotonic()
            GLib.timeout_add(30, self.appear)

        def appear(self):
            part = min(1, (time.monotonic() - self.born) / 0.5)
            self.set_opacity(1 - (1 - part) ** 3)
            return part < 1

        def resize_card(self):
            self.card.set_size_request(round(250 * SIZES[self.app.saved["size"]]), -1)

        # ---- place ----
        def place(self):
            display = Gdk.Display.get_default()
            monitor = display.get_primary_monitor() or display.get_monitor(0)
            area = monitor.get_workarea()
            size = self.get_preferred_size()[1]
            spot = self.app.saved["places"].get(self.key)
            if not spot:
                # A column down the right side, then further columns to its left.
                gap, x, y = 18, area.x + area.width, area.y + 18
                for other in self.app.saved["widgets"]:
                    card = self.app.cards.get(other)
                    mine = self if other == self.key else card
                    if mine is None or (mine is not self and other in self.app.saved["places"]):
                        continue
                    need = mine.get_preferred_size()[1]
                    if y + need.height > area.y + area.height and y > area.y + gap:
                        x, y = x - need.width - gap, area.y + gap
                    if mine is self:
                        spot = [x - need.width - gap, y]
                        break
                    y += need.height + gap
            # Keep it where it can be seen, on whichever screen it was put.
            screens = [display.get_monitor(i).get_workarea() for i in range(display.get_n_monitors())]
            if not any(s.x <= spot[0] + 40 <= s.x + s.width and s.y <= spot[1] + 20 <= s.y + s.height
                       for s in screens):
                spot = [area.x + 18, area.y + 18]
            else:
                home = next(s for s in screens if s.x <= spot[0] + 40 <= s.x + s.width
                            and s.y <= spot[1] + 20 <= s.y + s.height)
                spot = [max(home.x, min(spot[0], home.x + home.width - size.width)),
                        max(home.y, min(spot[1], home.y + home.height - size.height))]
            self.move(*map(int, spot))

        def pressed(self, _, event):
            if event.button == 1:
                x, y = self.get_position()
                self.grab = (event.x_root - x, event.y_root - y, x, y)

        def dragged(self, _, event):
            if self.grab:
                self.move(int(event.x_root - self.grab[0]), int(event.y_root - self.grab[1]))

        def dropped(self, _, event):
            if not self.grab:
                return
            spot = [int(event.x_root - self.grab[0]), int(event.y_root - self.grab[1])]
            moved = abs(spot[0] - self.grab[2]) + abs(spot[1] - self.grab[3]) > 4
            self.grab = None
            if moved:
                self.app.put(self.key, spot)

        # ---- the cards ----
        def lines(self, *kinds):
            made = [text(k) for k in kinds]
            for label in made:
                self.card.add(label)
            return made

        def fill(self):
            getattr(self, "fill_" + self.key)(self.app.news)

        def build_clock(self):
            self.time, self.date = self.lines("big", "soft")

        def fill_clock(self, news):
            now = time.localtime()
            self.time.set_text(time.strftime("%I:%M %p", now).lstrip("0"))
            self.date.set_text(time.strftime("%A, ", now) + str(now.tm_mday) + time.strftime(" %B", now))

        def build_weather(self):
            self.warm, self.sky = self.lines("big", "soft")

        def fill_weather(self, news):
            warm, sky = news["weather"]
            self.warm.set_visible(bool(warm))
            self.warm.set_text(warm)
            self.sky.set_text(sky)

        def build_stats(self):
            self.lines("head")[0].set_text("This computer")
            self.bars = {}
            for key, name in (("cpu", "CPU"), ("gpu", "GPU"), ("memory", "Memory"),
                              ("disk", "Storage"), ("battery", "Battery")):
                row, value, bar = Gtk.Box(), text(), Gtk.ProgressBar()
                label = text("soft")
                label.set_text(name)
                row.pack_start(label, True, True, 0)
                row.add(value)
                self.card.add(row)
                self.card.add(bar)
                self.bars[key] = value, bar

        def fill_stats(self, news):
            for key, (value, bar) in self.bars.items():
                level = news["stats"].get(key)
                value.set_text("–" if level is None else f"{level}%")
                bar.set_fraction((level or 0) / 100)

        def build_music(self):
            self.lines("head")[0].set_text("Now playing")
            self.song, self.artist = self.lines("title", "soft")
            self.keys = Gtk.Box(spacing=8, homogeneous=True, margin_top=6)
            for name, icon, what in (("Back", "media-skip-backward-symbolic", "Previous"),
                                     ("Play or pause", "media-playback-start-symbolic", "PlayPause"),
                                     ("Next", "media-skip-forward-symbolic", "Next")):
                button = Gtk.Button()
                button.set_image(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON))
                button.set_tooltip_text(name)
                button.get_accessible().set_name(name)
                button.connect("clicked", lambda _, what=what: self.app.media(what))
                self.keys.pack_start(button, True, True, 0)
                if what == "PlayPause":
                    self.play = button.get_image()
            self.card.add(self.keys)

        def fill_music(self, news):
            song = news["song"]
            self.song.set_text(song.get("title") or "Nothing playing")
            self.artist.set_text(", ".join(x for x in (song.get("artist"), song.get("app")) if x)
                                 or "Play something in any app")
            self.keys.set_sensitive(bool(song))
            self.play.set_from_icon_name("media-playback-pause-symbolic" if song.get("playing")
                                         else "media-playback-start-symbolic", Gtk.IconSize.BUTTON)

        def rows(self, items, empty, row):
            """Redraw a list only when it changed."""
            if items == self.shown:
                return
            self.shown = items
            for old in self.list.get_children():
                old.destroy()
            for item in items:
                self.list.add(row(item))
            if not items:
                note = text("soft")
                note.set_text(empty)
                self.list.add(note)
            self.list.show_all()

        def build_todos(self):
            self.lines("head")[0].set_text("To-do")
            self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            self.card.add(self.list)

        def fill_todos(self, news):
            def row(item):
                check, label = Gtk.CheckButton(), text(lines=2)
                label.set_text(item)
                check.add(label)
                check.connect("toggled", lambda *_: GLib.timeout_add(350, self.app.done, item))
                return check
            self.rows((self.app.saved["todos"] or [])[:8], "All done", row)

        def build_reminders(self):
            self.lines("head")[0].set_text("Reminders")
            self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
            self.card.add(self.list)

        def fill_reminders(self, news):
            def row(item):
                box, what, when = Gtk.Box(orientation=Gtk.Orientation.VERTICAL), text(), text("soft")
                what.set_text(item[0])
                when.set_text(item[1])
                box.add(what)
                box.add(when)
                return box
            now = time.time()
            self.rows([(i["text"] or i["kind"].capitalize(), reminders.row_text(i, now))
                       for i in reminders.load()[:5]], "Nothing planned", row)

    class Desktop(Gtk.Application):
        def __init__(self):
            super().__init__(application_id=APP_ID)
            self.cards: dict = {}
            self.saved = load()
            self.stamp = None
            self.css = None
            self.news = {"stats": {}, "song": {}, "weather": ("", "Set your city in Hika")}
            self.asked = (None, 0.0)          # the city and time of the last weather request

        def do_activate(self):
            if self.css:
                return                        # started twice
            self.css = Gtk.CssProvider()
            Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), self.css, 800)
            self.hold()
            Gdk.Screen.get_default().connect("monitors-changed", lambda *_: self.place_all())
            self.follow()
            GLib.timeout_add_seconds(1, self.follow)
            threading.Thread(target=self.watch, daemon=True).start()

        def follow(self):
            """Once a second: take over new choices, then refresh what is shown."""
            try:
                stamp = FILE.stat().st_mtime_ns
            except OSError:
                stamp = 0
            if stamp != self.stamp:
                self.stamp, before, self.saved = stamp, self.saved, load()
                self.css.load_from_data(style(self.saved["look"], SIZES[self.saved["size"]]))
                if not self.saved["widgets"]:
                    self.quit()
                    return False
                for key in [k for k in self.cards if k not in self.saved["widgets"]]:
                    self.cards.pop(key).destroy()
                for number, key in enumerate(self.saved["widgets"]):
                    if key not in self.cards:
                        self.cards[key] = Widget(self, key, number)
                    self.cards[key].resize_card()
                GLib.idle_add(self.place_all)
            for card in self.cards.values():
                card.fill()
            return True

        def place_all(self):
            for card in self.cards.values():
                if not card.grab:
                    card.place()
            return False

        def put(self, key, spot):
            change(lambda saved: saved["places"].update({key: spot}))
            self.saved["places"][key] = spot

        def done(self, item):
            change_todos({"remove": item})
            self.follow()
            return False

        def media(self, what):
            threading.Thread(target=media.command, args=(what,), daemon=True).start()

        def watch(self):
            """Background thread for everything that may take a moment."""
            while True:
                on, city = self.saved["widgets"], self.saved["city"]
                if "stats" in on:
                    self.news["stats"] = dict(stats.read())
                if "music" in on:
                    self.news["song"] = media.now_playing()
                if "weather" in on:
                    self.news["weather"] = self.look_outside(city)
                time.sleep(2.5)

        def look_outside(self, city):
            if not city:
                return "", "Set your city in Hika"
            then = self.news["weather"]
            if self.asked[0] == city and time.monotonic() < self.asked[1]:
                return then
            try:
                now, wait = weather_text(city), WEATHER_EVERY
            except (OSError, ValueError, KeyError, TypeError):
                now, wait = (then if self.asked[0] == city and then[0] else
                             ("", "Weather is unavailable right now")), 120
            self.asked = (city, time.monotonic() + wait)
            return now

    return Desktop().run([sys.argv[0]])


if __name__ == "__main__":
    sys.exit(main())
