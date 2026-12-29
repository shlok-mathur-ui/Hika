"""Hika's own music: free internet radio, by kind of music.

Stations come from Radio Browser (radio-browser.info), a free public list that
needs no account. Only the kind of music is sent there. Playing happens in a
helper process that acts like any other music app, so the player in Hika,
Thread, the desktop widget and the keyboard's media keys all work with it.
"""
from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from urllib.parse import quote

LIST = "https://all.api.radio-browser.info/json/stations/search?tag={}" \
       "&hidebroken=true&order=votes&reverse=true&limit=40"
# What people say, and the tag the list uses.
KINDS = {k: k for k in (
    "lofi jazz classical piano ambient chillout rock metal pop dance techno house trance electronic "
    "blues country folk reggae soul funk disco punk indie bollywood punjabi hindi tamil telugu "
    "devotional bhajan kpop anime latin salsa christmas 60s 70s 80s 90s oldies "
    "news").split()} | {
    "lo-fi": "lofi", "lo fi": "lofi", "chill": "chillout", "relaxing": "ambient", "calm": "ambient",
    "sleep": "ambient", "study": "lofi", "focus": "lofi", "party": "dance", "edm": "electronic",
    "hip hop": "hip hop", "hip-hop": "hip hop", "rap": "hip hop", "k-pop": "kpop", "romantic": "love songs",
    "old hindi": "old hindi", "ghazal": "ghazal", "workout": "dance", "r&b": "rnb", "synthwave": "synthwave"}


class RadioError(Exception):
    """A problem worth showing to the person, in plain words."""


def stations(kind: str) -> list[list[str]]:
    """[name, address] of stations this computer can play, best liked first."""
    request = urllib.request.Request(LIST.format(quote(kind)), headers={"User-Agent": "Hika/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=8) as r:
            found = json.load(r)
    except (OSError, ValueError) as e:
        raise RadioError("The station list can't be reached. Check your internet connection.") from e
    good, seen = [], set()
    for s in found if isinstance(found, list) else []:
        name, url = " ".join(str(s.get("name", "")).split())[:80], str(s.get("url_resolved", ""))
        if (name and name.lower() not in seen and url.startswith(("https://", "http://"))
                and s.get("codec") in ("MP3", "OGG") and not s.get("hls")):
            seen.add(name.lower())
            good.append([name, url])
    return good[:12]


class Radio:
    """The app's side. Closing the helper's input stops the music."""

    def __init__(self):
        self._lock, self._process = threading.Lock(), None

    def play(self, kind: str) -> str:
        """Start a kind of music. Returns the station that is really playing."""
        found = stations(KINDS.get(kind, kind))
        if not found:
            raise RadioError(f"I couldn't find a {kind} station.")
        self.stop()
        with self._lock:
            self._process = p = subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve())], stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            p.stdin.write(json.dumps(found) + "\n")
            p.stdin.flush()
        # It says the station's name once there is sound, or ends when none works.
        name = p.stdout.readline().strip()
        if not name:
            raise RadioError(f"No {kind} station answered. Try again, or another kind of music.")
        return name

    def playing(self) -> bool:
        with self._lock:
            return bool(self._process and self._process.poll() is None)

    def stop(self) -> None:
        with self._lock:
            p, self._process = self._process, None
        if p:
            for pipe in (p.stdin, p.stdout):
                try:
                    pipe.close()
                except OSError:
                    pass
            try:
                p.wait(3)
            except subprocess.TimeoutExpired:
                p.kill()


radio = Radio()

# ---- the helper -----------------------------------------------------------
INTERFACES = """<node>
<interface name="org.mpris.MediaPlayer2">
 <method name="Raise"/><method name="Quit"/>
 <property name="CanQuit" type="b" access="read"/><property name="CanRaise" type="b" access="read"/>
 <property name="HasTrackList" type="b" access="read"/><property name="Identity" type="s" access="read"/>
 <property name="SupportedUriSchemes" type="as" access="read"/>
 <property name="SupportedMimeTypes" type="as" access="read"/>
</interface>
<interface name="org.mpris.MediaPlayer2.Player">
 <method name="Next"/><method name="Previous"/><method name="Pause"/><method name="PlayPause"/>
 <method name="Stop"/><method name="Play"/>
 <property name="PlaybackStatus" type="s" access="read"/><property name="Metadata" type="a{sv}" access="read"/>
 <property name="Position" type="x" access="read"/><property name="Volume" type="d" access="read"/>
 <property name="Rate" type="d" access="read"/><property name="MinimumRate" type="d" access="read"/>
 <property name="MaximumRate" type="d" access="read"/>
 <property name="CanGoNext" type="b" access="read"/><property name="CanGoPrevious" type="b" access="read"/>
 <property name="CanPlay" type="b" access="read"/><property name="CanPause" type="b" access="read"/>
 <property name="CanSeek" type="b" access="read"/><property name="CanControl" type="b" access="read"/>
</interface></node>"""
PATIENCE = 8       # seconds to wait for a station before trying the next one


def main() -> None:
    import gi
    gi.require_version("Gst", "1.0")
    from gi.repository import Gio, GLib, Gst
    found = json.loads(sys.stdin.readline())
    Gst.init(None)
    loop, V = GLib.MainLoop(), GLib.Variant
    player = Gst.ElementFactory.make("playbin")
    player.set_property("video-sink", Gst.ElementFactory.make("fakesink"))
    if "--silent" in sys.argv:           # for the tests
        player.set_property("audio-sink", Gst.ElementFactory.make("fakesink"))
        player.get_property("audio-sink").set_property("sync", True)
    now = {"at": 0, "song": "", "status": "Stopped", "told": False, "failed": 0, "since": 0.0}
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)

    def facts() -> dict:
        name = found[now["at"]][0]
        song = {"mpris:trackid": V("o", f"/hika/station/{now['at']}"),
                "xesam:title": V("s", now["song"] or name)}
        if now["song"]:
            song["xesam:artist"] = V("as", [name])
        return {"PlaybackStatus": V("s", now["status"]), "Metadata": V("a{sv}", song),
                "Position": V("x", 0), "Volume": V("d", 1.0), "Rate": V("d", 1.0),
                "MinimumRate": V("d", 1.0), "MaximumRate": V("d", 1.0),
                **{k: V("b", k != "CanSeek") for k in (
                    "CanGoNext", "CanGoPrevious", "CanPlay", "CanPause", "CanSeek", "CanControl")}}

    def tell():
        changed = {k: v for k, v in facts().items() if k in ("PlaybackStatus", "Metadata")}
        bus.emit_signal(None, "/org/mpris/MediaPlayer2", "org.freedesktop.DBus.Properties",
                        "PropertiesChanged", V("(sa{sv}as)", (
                            "org.mpris.MediaPlayer2.Player", changed, [])))

    def tune(step=0):
        now.update(at=(now["at"] + step) % len(found), song="", since=time.monotonic(), status="Playing")
        player.set_state(Gst.State.NULL)
        player.set_property("uri", found[now["at"]][1])
        player.set_state(Gst.State.PLAYING)
        tell()

    def pause():           # radio is live, so pausing lets go of the station
        player.set_state(Gst.State.NULL)
        now["status"] = "Paused"
        tell()

    def failed():
        now["failed"] += 1
        if now["failed"] >= len(found):
            loop.quit()
        else:
            tune(1)

    def message(_, m):
        if m.type in (Gst.MessageType.ERROR, Gst.MessageType.EOS):
            if now["status"] == "Playing":
                failed()
        elif m.type == Gst.MessageType.TAG:
            ok, title = m.parse_tag().get_string("title")
            title = " ".join(title.split())[:120] if ok else ""
            if title.strip(" -") and title != now["song"]:
                now["song"] = title
                tell()
        elif m.type == Gst.MessageType.STATE_CHANGED and m.src == player:
            if m.parse_state_changed()[1] == Gst.State.PLAYING:
                now["failed"], now["since"] = 0, 0.0
                if not now["told"]:
                    now["told"] = True
                    print(found[now["at"]][0], flush=True)

    def watch():
        if now["status"] == "Playing" and now["since"] and time.monotonic() - now["since"] > PATIENCE:
            failed()
        return True

    does = {"Play": lambda: now["status"] == "Playing" or tune(), "Pause": pause, "Stop": pause,
            "PlayPause": lambda: pause() if now["status"] == "Playing" else tune(),
            "Next": lambda: tune(1), "Previous": lambda: tune(-1), "Quit": loop.quit}

    def called(_, __, ___, ____, method, _____, answer):
        answer.return_value(None)
        if method in does:
            does[method]()

    about = {"CanQuit": V("b", True), "CanRaise": V("b", False), "HasTrackList": V("b", False),
             "Identity": V("s", "Hika"), "SupportedUriSchemes": V("as", []),
             "SupportedMimeTypes": V("as", [])}
    for interface in Gio.DBusNodeInfo.new_for_xml(INTERFACES).interfaces:
        bus.register_object("/org/mpris/MediaPlayer2", interface, called,
                            lambda *a: (about | facts())[a[4]], None)
    Gio.bus_own_name_on_connection(bus, "org.mpris.MediaPlayer2.hika",
                                   Gio.BusNameOwnerFlags.NONE, None, None)
    messages = player.get_bus()
    messages.add_signal_watch()
    messages.connect("message", message)
    GLib.timeout_add(500, watch)
    # The app closing its end of the pipe means stop.
    threading.Thread(target=lambda: (sys.stdin.read(), GLib.idle_add(loop.quit)), daemon=True).start()
    tune()
    loop.run()
    player.set_state(Gst.State.NULL)


if __name__ == "__main__":
    main()
