"""Makes pictures from words with Pollinations (the free Flux model, no key needed), and keeps
them, with the pixel art, in the Hika folder inside Pictures. Only the words are sent."""
from __future__ import annotations

import base64
import binascii
import os
import random
import re
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

SERVICE = "https://image.pollinations.ai/prompt/"
STYLES = {"": ("Any style", ""), "photo": ("Photo", "realistic photograph, natural light, sharp detail"),
          "anime": ("Anime", "anime illustration, clean lines, vivid colours"),
          "3d": ("3D", "cute 3D render, soft studio light"), "pixel": ("Pixel art", "pixel art, 16-bit game sprite"),
          "paint": ("Painting", "oil painting, visible brush strokes"), "sketch": ("Sketch", "pencil sketch on white paper"),
          "logo": ("Logo", "simple flat vector logo, plain background")}
SHAPES = {"square": ("Square", 768, 768), "wide": ("Wide", 1024, 576), "tall": ("Tall", 576, 1024)}
NAME = re.compile(r"[\w-]{1,80}\.(?:jpg|png)")
WANT = re.compile(
    r"(?:(?:draw|generate|create|make|paint|design)(?: me)? (?:an? |the |some )?(?:\w+ )?(?:picture|image|photo|drawing|painting|wallpaper|logo|sketch|art)s? (?:of|about|with|showing|for) (.+)"
    r"|(?:draw|paint)(?: me)? ((?:an?|the|some|my) .+))", re.I)
_one_at_a_time = threading.Lock()


class PictureError(Exception):
    """A problem worth showing to the person, in plain words."""


def wanted(text: str) -> str:
    """What to draw, when that is what was asked, else ''."""
    m = WANT.fullmatch(text.strip(" .!"))
    if not m:
        return ""
    # "draw a logo for my shop" keeps the word logo, which says how it should look.
    kind = re.search(r"\b(logo|wallpaper|sketch|painting)\b", text[:m.start(1)] if m[1] else "", re.I)
    return f"{kind[1].lower()}: {m[1]}" if kind else m[1] or m[2]


def folder() -> Path:
    try:
        where = subprocess.run(["xdg-user-dir", "PICTURES"], capture_output=True, text=True, timeout=2).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        where = ""
    pictures = Path(where) if where and Path(where) != Path.home() else Path.home() / "Pictures"
    return pictures / "Hika"


def _keep(name: str, data: bytes, ending: str) -> str:
    where = folder()
    where.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "picture"
    file = where / f"{name}-{time.strftime('%Y%m%d-%H%M%S')}.{ending}"
    file.write_bytes(data)
    return file.name



STYLE_WORDS = [
    (r"\banime\b", "anime"),
    (r"\b(?:photo|photograph|photorealistic|realistic)\b", "photo"),
    (r"\b(?:3d|three-?d|render)\b", "3d"),
    (r"\b(?:pixel|8-?bit|16-?bit)\b", "pixel"),
    (r"\b(?:oil painting|painting|painted|watercolou?r)\b", "paint"),
    (r"\b(?:sketch|pencil|doodle|line art)\b", "sketch"),
    (r"\blogo\b", "logo"),
]
_WIDE = re.compile(r"\b(?:wallpaper|landscape|desktop|banner|cover|header|background|widescreen)\b", re.I)
_TALL = re.compile(r"\b(?:phone|portrait|poster|story|vertical|tall)\b", re.I)


def hint(text: str) -> tuple[str, str]:
    """A (style, shape) preset guessed from the words; '' / 'square' when none fits."""
    style = ""
    for pattern, name in STYLE_WORDS:
        if re.search(pattern, text, re.I):
            style = name
            break
    shape = "tall" if _TALL.search(text) else "wide" if _WIDE.search(text) else "square"
    return style, shape


def make(words, style="", shape="square") -> str:
    """Draws it, keeps it, and gives the file's name."""
    words = " ".join(words.split())[:500] if isinstance(words, str) else ""
    if not words:
        raise PictureError("Say what the picture should show.")
    look = STYLES.get(style if isinstance(style, str) else "", STYLES[""])[1]
    _, wide, tall = SHAPES.get(shape if isinstance(shape, str) else "", SHAPES["square"])
    address = SERVICE + urllib.parse.quote(f"{words}, {look}" if look else words, safe="") + "?" + urllib.parse.urlencode(
        {"width": wide, "height": tall, "seed": random.randint(1, 10**9), "model": "flux",
         "enhance": "true", "safe": "true", "private": "true"})
    if not _one_at_a_time.acquire(blocking=False):
        raise PictureError("I'm still drawing the last picture. One moment.")
    try:
        request = urllib.request.Request(address, headers={"User-Agent": "desktop-chat/1.0"})
        with urllib.request.urlopen(request, timeout=90) as r:
            data = r.read(15_000_000)
    except urllib.error.HTTPError as e:
        e.close()
        raise PictureError("The free picture service is busy. Wait a minute and try again." if e.code in (402, 429, 502, 503, 504) else
                           "The picture service wouldn't draw that. Try other words.") from e
    except OSError as e:
        raise PictureError("Can't reach the picture service. Check your internet connection.") from e
    finally:
        _one_at_a_time.release()
    ending = "jpg" if data.startswith(b"\xff\xd8\xff") else "png" if data.startswith(b"\x89PNG") else ""
    if not ending:
        raise PictureError("The picture came back broken. Try again.")
    return _keep(words, data, ending)


def save(png) -> str:
    """Keeps a drawing from the pixel studio."""
    try:
        data = base64.b64decode(str(png).removeprefix("data:image/png;base64,"), validate=True)
    except (binascii.Error, ValueError):
        data = b""
    if not data.startswith(b"\x89PNG"):
        raise PictureError("That drawing could not be read.")
    return _keep("pixel art", data, "png")


def recent(count: int = 12) -> list[str]:
    try:
        files = [f for f in folder().iterdir() if NAME.fullmatch(f.name) and f.is_file()]
    except OSError:
        return []
    return [f.name for f in sorted(files, key=lambda f: -f.stat().st_mtime)[:count]]


def path(name) -> Path | None:
    """The file with this name in the Hika folder, and nothing outside it."""
    if not isinstance(name, str) or not NAME.fullmatch(name):
        return None
    file = folder() / name
    return file if file.is_file() and not file.is_symlink() else None


def open_(name="") -> None:
    target = path(name) or folder()
    target.mkdir(parents=True, exist_ok=True) if target == folder() else None
    subprocess.Popen(["gio", "open", os.fspath(target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
