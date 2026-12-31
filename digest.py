"""Pull the readable text out of a local file or a web page, so Hika can
summarize it. Keyless: a plain urllib fetch, no services, no API key.

The text goes to whichever engine the user has picked (local stays local).
"""
import html
import re
import urllib.request
from pathlib import Path

LIMIT = 200_000                       # characters of text we keep at most
TEXTY = {".txt", ".md", ".markdown", ".rst", ".csv", ".log", ".json", ".py",
         ".js", ".ts", ".html", ".htm", ".xml", ".yaml", ".yml", ".ini", ".cfg", ".tex"}


class DigestError(Exception):
    """A problem worth showing to the person, in plain words."""


def _strip_html(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style|noscript|head)[^>]*>.*?</\1>", " ", raw)
    raw = re.sub(r"(?s)<!--.*?-->", " ", raw)
    raw = re.sub(r"(?i)<(?:br|/p|/div|/h[1-6]|/li|/tr|/section)\s*/?>", "\n", raw)
    raw = re.sub(r"<[^>]+>", " ", raw)
    raw = html.unescape(raw)
    raw = re.sub(r"[ \t\r\f]+", " ", raw)
    raw = re.sub(r"\n[ \t]*\n[ \t]*\n+", "\n\n", raw)
    return raw.strip()


def fetch_page(url: str) -> str:
    if not re.match(r"https?://", url, re.I):
        url = "https://" + url
    request = urllib.request.Request(url, headers={"User-Agent": "Hika/1.0 (local assistant)"})
    try:
        with urllib.request.urlopen(request, timeout=20) as reply:   # noqa: S310 (user-supplied URL)
            content_type = reply.headers.get_content_type()
            data = reply.read(LIMIT * 4)
    except Exception as e:                                           # urllib raises many kinds
        raise DigestError(f"I couldn't open that page ({e.__class__.__name__}).")
    text = data.decode("utf-8", "replace")
    if "html" in content_type:
        text = _strip_html(text)
    text = text.strip()
    if len(text) < 20:
        raise DigestError("That page didn't have any readable text I could use.")
    return text[:LIMIT]


def read_file(path: str) -> str:
    spot = Path(path).expanduser()
    if not spot.is_file():
        raise DigestError(f"I couldn't find a file at {path}.")
    if spot.suffix.lower() not in TEXTY:
        raise DigestError(f"I can only read text files for now, not {spot.suffix or 'that kind of file'}.")
    try:
        raw = spot.read_text("utf-8", errors="replace")
    except OSError as e:
        raise DigestError(f"I couldn't read that file ({e.__class__.__name__}).")
    if spot.suffix.lower() in {".html", ".htm"}:
        raw = _strip_html(raw)
    raw = raw.strip()
    if not raw:
        raise DigestError("That file is empty.")
    return raw[:LIMIT]


def gather(source: str, kind: str) -> str:
    """The text of a page (kind 'url') or a file (kind 'file')."""
    return fetch_page(source) if kind == "url" else read_file(source)
