#!/usr/bin/env python3
"""What Hika just did, on a card above every window, until the person hides it.

The app starts this file as a helper and sends it the cards, one line of JSON at a time.
It sends back the number of a card whose cross was clicked. Nothing is written to disk
except where the card was dragged to.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import hika

FILE = Path.home() / ".local/share/jarvis/card.json"
LONGEST, MOST, WIDE = 1200, 3, 330
USUAL = {"page": "#0f1320", "text": "#eceef5", "muted": "#a7aec1", "accent": "#7cc4ff"}


class Board:
    """The app's side: what is on the cards now."""

    def __init__(self):
        self._lock = threading.Lock()
        self._cards: list[dict] = []
        self._hidden: list[dict] = []
        self._look = dict(USUAL)
        self._next = 1
        self._process = None

    def show(self, asked, said, picture: Path | None = None, question: bool = False, look=None) -> int:
        said = str(said or "").strip()[:LONGEST]
        with self._lock:
            if isinstance(look, dict):
                self._look = {k: look[k] if re.fullmatch(r"#[0-9a-f]{6}", str(look.get(k))) else v for k, v in USUAL.items()}
            if said or picture:
                # A question is over once the next thing happens.
                self._cards = [c for c in self._cards if not c["question"]]
                self._cards.insert(0, {"id": self._next, "asked": str(asked or "").strip()[:120], "said": said,
                                       "picture": str(picture or ""), "question": question})
                self._next += 1
                del self._cards[MOST:]
            self._send()
            return len(self._cards)

    def hide(self) -> int:
        """Takes everything away, and says how many cards there were."""
        with self._lock:
            gone, self._cards = self._cards, []
            self._hidden = gone or self._hidden
            self._send()
            return len(gone)

    def back(self) -> int:
        with self._lock:
            self._cards = self._cards or self._hidden
            self._send()
            return len(self._cards)

    def kept(self) -> str:
        """For the app's new self, when it updates."""
        with self._lock:
            return json.dumps([self._cards, self._look]) if self._cards else ""

    def restore(self, kept: str) -> None:
        try:
            cards, look = json.loads(kept)
        except ValueError:
            return
        for c in reversed(cards):
            self.show(c["asked"], c["said"], c["picture"] or None, c["question"], look)

    def close(self) -> None:
        with self._lock:
            self._cards = []
            self._send()

    def _send(self) -> None:
        alive = self._process and self._process.poll() is None
        if self._cards and not alive and hika.available():
            self._process = subprocess.Popen([sys.executable, str(Path(__file__).resolve())], stdin=subprocess.PIPE,
                                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            threading.Thread(target=self._listen, args=(self._process,), daemon=True).start()
            alive = True
        if not alive:
            return
        try:
            self._process.stdin.write(json.dumps({"cards": self._cards, "look": self._look}).encode() + b"\n")
            self._process.stdin.flush()
            if not self._cards:
                self._process.stdin.close()       # it fades out and ends
                self._process = None
        except OSError:
            self._process = None

    def _listen(self, process) -> None:
        for line in process.stdout:
            if line.strip().isdigit():
                with self._lock:
                    if process is self._process:
                        self._cards = [c for c in self._cards if c["id"] != int(line)]
                        self._send()
        process.wait()


board = Board()


# ---- the helper's side ----
def style(look: dict) -> bytes:
    return f"""
window {{ background: transparent; }}
.card {{ background: alpha({look['page']}, .95); color: {look['text']}; border-radius: 18px;
  border: 1px solid alpha({look['text']}, .18); padding: 12px 14px 14px; font-size: 14.5px; }}
.asked {{ color: {look['accent']}; font-weight: 600; font-size: 13px; }}
.older {{ color: {look['muted']}; }}
.card button {{ background: none; color: {look['muted']}; border: 0; box-shadow: none; text-shadow: none;
  min-height: 22px; min-width: 22px; padding: 0 4px; font-size: 17px; }}
.card button:hover {{ color: {look['text']}; background: alpha({look['text']}, .12); border-radius: 8px; }}
""".encode()


def fill(box, cards: list[dict], drop) -> None:
    """Puts the cards, newest first, into a GTK box."""
    from gi.repository import GdkPixbuf, GLib, Gtk, Pango
    for old in box.get_children():
        old.destroy()

    def label(words, kind, lines):
        made = Gtk.Label(label=words, xalign=0, yalign=0)
        made.set_line_wrap(True)
        made.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        made.set_lines(lines)
        made.set_ellipsize(Pango.EllipsizeMode.END)
        made.set_max_width_chars(1)              # as wide as the card, never wider
        made.set_hexpand(True)
        if kind:
            made.get_style_context().add_class(kind)
        return made
    for i, c in enumerate(cards):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        card.get_style_context().add_class("card")
        card.set_size_request(WIDE, -1)
        head = Gtk.Box(spacing=6)
        cross = Gtk.Button(label="×")
        cross.get_accessible().set_name("Hide")
        cross.set_valign(Gtk.Align.START)
        cross.connect("clicked", lambda _, number=c["id"]: drop(number))
        head.pack_start(label(c["asked"] or "Hika", "asked", 2), True, True, 0)
        head.pack_end(cross, False, False, 0)
        card.add(head)
        if c["said"]:
            card.add(label(c["said"], "older" if i else "", 2 if i else 14))
        if c["picture"]:
            try:
                size = 90 if i else WIDE - 30
                card.add(Gtk.Image.new_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_size(c["picture"], size, size)))
            except GLib.Error:
                pass                             # the picture was moved away
        box.add(card)
    box.show_all()


def saved_spot():
    try:
        x, y = json.loads(FILE.read_text())
        return int(x), int(y)
    except (OSError, ValueError, TypeError):
        return None


def main() -> int:
    # Wayland windows can't choose their place, so use the X11 way in.
    os.environ["GDK_BACKEND"] = "x11"
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, GLib, Gtk

    class Cards(Gtk.Window):
        def __init__(self):
            super().__init__(title=os.environ.get("HIKA_CARD_TITLE", "Hika on screen"))
            self.set_decorated(False)
            self.set_resizable(False)
            self.set_accept_focus(False)          # what the person is typing goes on
            self.set_skip_taskbar_hint(True)
            self.set_skip_pager_hint(True)
            self.set_type_hint(Gdk.WindowTypeHint.DOCK)
            self.set_keep_above(True)
            self.stick()
            self.set_app_paintable(True)
            if visual := self.get_screen().get_rgba_visual():
                self.set_visual(visual)
            self.css = Gtk.CssProvider()
            Gtk.StyleContext.add_provider_for_screen(self.get_screen(), self.css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            self.add(self.box)
            self.grab, self.ending, self.seen = None, False, 0.0
            self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
                            | Gdk.EventMask.BUTTON1_MOTION_MASK)
            self.connect("button-press-event", self.pressed)
            self.connect("motion-notify-event", self.dragged)
            self.connect("button-release-event", self.dropped)
            self.set_opacity(0)
            threading.Thread(target=self.listen, daemon=True).start()

        def listen(self):
            for line in sys.stdin:
                GLib.idle_add(self.hear, json.loads(line))
            GLib.idle_add(self.leave)

        def hear(self, message):
            if message["cards"]:
                self.css.load_from_data(style(message["look"]))
                fill(self.box, message["cards"], lambda number: print(number, flush=True))
                self.place()
                self.show()
                self.place()
                self.fade(1)
            return False

        def leave(self):
            self.ending = True
            self.fade(0)
            return False

        def fade(self, goal):
            begun, start = time.monotonic(), self.get_opacity()

            def step():
                part = min(1, (time.monotonic() - begun) / 0.25)
                self.set_opacity(start + (goal - start) * part)
                if part == 1 and self.ending:
                    Gtk.main_quit()
                return part < 1
            GLib.timeout_add(16, step)

        def place(self):
            display = Gdk.Display.get_default()
            spot, size = saved_spot(), self.get_preferred_size()[1]
            monitor = display.get_monitor_at_point(*spot) if spot else display.get_primary_monitor() or display.get_monitor(0)
            a = monitor.get_workarea()
            x, y = spot or (a.x + a.width - size.width - 16, a.y + 16)
            self.move(max(a.x, min(x, a.x + a.width - size.width)), max(a.y, min(y, a.y + a.height - size.height)))

        def pressed(self, _, event):
            if event.button == 1:
                x, y = self.get_position()
                self.grab = (event.x_root - x, event.y_root - y, x, y)

        def dragged(self, _, event):
            if self.grab:
                self.move(int(event.x_root - self.grab[0]), int(event.y_root - self.grab[1]))

        def dropped(self, _, event):
            if self.grab:
                x, y = int(event.x_root - self.grab[0]), int(event.y_root - self.grab[1])
                if abs(x - self.grab[2]) + abs(y - self.grab[3]) > 4:
                    FILE.parent.mkdir(parents=True, exist_ok=True)
                    FILE.write_text(json.dumps([x, y]))
                self.grab = None

    Cards()
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
