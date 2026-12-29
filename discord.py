"""Post to a Discord channel through a link the person made there (a webhook).

The link lets anyone who has it post, so it is kept in the system's password
store and never handed back to the page.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

LINK = re.compile(r"https://(?:(?:canary|ptb)\.)?discord(?:app)?\.com/api/(?:v\d+/)?webhooks/\d+/[\w-]+")
LONGEST = 2000


class DiscordError(Exception):
    """A problem worth showing to the person, in plain words."""


def _store():
    try:
        import gi
        gi.require_version("Secret", "1")
        from gi.repository import Secret
    except (ImportError, ValueError) as e:
        raise DiscordError("This computer has no password store to keep the link in.") from e
    return Secret, Secret.Schema.new("local.hika.link", Secret.SchemaFlags.NONE,
                                     {"for": Secret.SchemaAttributeType.STRING})


def load() -> str:
    try:
        Secret, schema = _store()
        return Secret.password_lookup_sync(schema, {"for": "discord"}, None) or ""
    except Exception:         # locked, missing or refused: the same as not set up
        return ""


def save(link) -> None:
    """Keep a new link, or forget the old one when it is empty."""
    link = link.strip() if isinstance(link, str) else ""
    if link and not LINK.fullmatch(link):
        raise DiscordError("That isn't a Discord webhook link. It starts with https://discord.com/api/webhooks/")
    Secret, schema = _store()
    try:
        if link:
            Secret.password_store_sync(schema, {"for": "discord"}, Secret.COLLECTION_DEFAULT,
                                       "Hika: Discord channel link", link, None)
        else:
            Secret.password_clear_sync(schema, {"for": "discord"}, None)
    except Exception as e:
        raise DiscordError("The password store didn't accept the change.") from e


def post(text: str) -> None:
    link = load()
    if not link:
        raise DiscordError("Add your Discord channel's link in Settings first.")
    # No one is pinged, whatever the text says.
    body = json.dumps({"content": text[:LONGEST], "allowed_mentions": {"parse": []}}).encode()
    request = urllib.request.Request(link + "?wait=true", body, {
        "Content-Type": "application/json", "User-Agent": "Hika/1.0"})
    try:
        urllib.request.urlopen(request, timeout=15).close()
    except urllib.error.HTTPError as e:
        e.close()
        raise DiscordError("Discord no longer accepts that link. Make a new one and add it in Settings."
                           if e.code in (401, 403, 404) else
                           "Discord is busy. Try again in a minute." if e.code == 429 else
                           f"Discord refused the post (error {e.code}).") from e
    except OSError as e:
        # It may have arrived before the connection broke, so don't claim either way.
        raise DiscordError("Discord didn't answer. Check the channel before trying again.") from e
