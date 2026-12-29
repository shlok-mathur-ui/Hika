"""What is playing, and play/pause/skip, for any Linux music or video player."""
from __future__ import annotations

import re
import subprocess
import time
from pathlib import Path
from urllib.parse import unquote, urlparse

PREFIX = "org.mpris.MediaPlayer2."
PATH, PLAYER = "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Player"
COMMANDS = {"PlayPause", "Play", "Pause", "Next", "Previous"}
SPEAKER = "@DEFAULT_AUDIO_SINK@"
_heard: tuple[float, dict | None] = (0.0, None)


def _wpctl(*words: str) -> str:
    return subprocess.run(["wpctl", *words], capture_output=True, text=True, timeout=3, check=True).stdout


def sound(again_after: float = 3) -> dict | None:
    """{"volume": 0 to 100, "muted": bool}, or None when it can't be read."""
    global _heard
    now = time.monotonic()
    if _heard[0] and now - _heard[0] < again_after:
        return _heard[1]
    try:
        said = _wpctl("get-volume", SPEAKER)
        level = re.search(r"[\d.]+", said)
        found = {"volume": round(float(level[0]) * 100), "muted": "MUTED" in said} if level else None
    except (OSError, ValueError, subprocess.SubprocessError):
        found = None
    _heard = (now, found)
    return found


def set_sound(volume=None, muted=None) -> dict | None:
    """Changes what is given and says how it is now."""
    try:
        if isinstance(volume, (int, float)) and not isinstance(volume, bool):
            _wpctl("set-volume", "-l", "1.0", SPEAKER, f"{min(100, max(0, round(volume)))}%")
        if isinstance(muted, bool):
            _wpctl("set-mute", SPEAKER, "1" if muted else "0")
    except (OSError, subprocess.SubprocessError):
        pass                   # the answer below shows that nothing changed
    return sound(0)


def _call(dest, path, interface, method, args=None):
    from gi.repository import Gio
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    return bus.call_sync(dest, path, interface, method, args, None,
                         Gio.DBusCallFlags.NONE, 1500, None).unpack()


def now_playing() -> dict:
    """The active player's song, or {} when there is none."""
    try:
        from gi.repository import GLib
        names = _call("org.freedesktop.DBus", "/org/freedesktop/DBus",
                      "org.freedesktop.DBus", "ListNames")[0]
    except Exception:      # no GTK libraries or no desktop session
        return {}
    found = []
    for name in sorted(n for n in names if n.startswith(PREFIX)):
        try:
            info = _call(name, PATH, "org.freedesktop.DBus.Properties", "GetAll",
                         GLib.Variant("(s)", (PLAYER,)))[0]
        except GLib.Error:
            continue       # the player closed or did not answer
        song = info.get("Metadata") or {}
        title = str(song.get("xesam:title") or "")
        if title:
            artist = song.get("xesam:artist") or []
            found.append({
                "player": name, "title": title,
                "artist": ", ".join(artist) if isinstance(artist, list) else str(artist),
                "art": str(song.get("mpris:artUrl") or ""),
                "length": _seconds(song.get("mpris:length")),
                "position": _seconds(info.get("Position")),
                "app": name[len(PREFIX):].split(".")[0].capitalize(),
                "playing": info.get("PlaybackStatus") == "Playing"})
    return next((f for f in found if f["playing"]), found[0] if found else {})


def _seconds(microseconds) -> int:
    return int(microseconds) // 1_000_000 if isinstance(microseconds, (int, float)) else 0


def cover() -> tuple[bytes, str]:
    """The current song's cover when the player keeps it as a local picture."""
    address = urlparse(now_playing().get("art", ""))
    if address.scheme != "file":
        return b"", ""
    try:
        with Path(unquote(address.path)).open("rb") as f:
            data = f.read(8_000_000)
    except OSError:
        return b"", ""
    # Only real pictures are passed on, whatever the player says the file is.
    for start, kind in ((b"\x89PNG", "image/png"), (b"\xff\xd8\xff", "image/jpeg"),
                        (b"GIF8", "image/gif"), (b"RIFF", "image/webp")):
        if data.startswith(start):
            return data, kind
    return b"", ""


def command(what: str) -> bool:
    """Send play, pause or skip. False when no player accepted it."""
    song = now_playing()
    if what not in COMMANDS or not song:
        return False
    try:
        _call(song["player"], PATH, PLAYER, what)
        return True
    except Exception:
        return False
