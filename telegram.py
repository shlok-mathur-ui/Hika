"""Send yourself a message on Telegram, through a bot you make with @BotFather.

The bot token is the person's own, kept in the system password store and never
handed back to the page (the same rule as the Discord link and the AI keys).
Hika asks before every message, and sends only to the chat that set the bot up
— found from the bot's own recent updates, so no one else's chat is used.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlencode

SAVED = Path.home() / ".local/share/jarvis/telegram.json"
API = "https://api.telegram.org/bot"
TOKEN = re.compile(r"\d{6,}:[A-Za-z0-9_-]{30,}")
LONGEST = 4000


class TelegramError(Exception):
    """A problem worth showing to the person, in plain words."""


# ---- where the token is (same store as keys.py / discord.py) ----------------

def _store():
    try:
        import gi
        gi.require_version("Secret", "1")
        from gi.repository import Secret
    except (ImportError, ValueError) as e:
        raise TelegramError("This computer has no password store to keep the token in.") from e
    return Secret, Secret.Schema.new("local.hika.bot", Secret.SchemaFlags.NONE,
                                     {"for": Secret.SchemaAttributeType.STRING})


def _token() -> str:
    try:
        Secret, schema = _store()
        return Secret.password_lookup_sync(schema, {"for": "telegram"}, None) or ""
    except Exception:          # locked, missing or refused: the same as not set up
        return ""


def _keep(token: str) -> None:
    Secret, schema = _store()
    try:
        if token:
            Secret.password_store_sync(schema, {"for": "telegram"}, Secret.COLLECTION_DEFAULT,
                                       "Hika: Telegram bot token", token, None)
        else:
            Secret.password_clear_sync(schema, {"for": "telegram"}, None)
    except Exception as e:
        raise TelegramError("The password store didn't accept the change.") from e


# ---- the chat it writes to --------------------------------------------------

def _load() -> dict:
    try:
        raw = json.loads(SAVED.read_text())
        return {"chat": int(raw["chat"]), "who": str(raw.get("who", ""))}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def ready() -> bool:
    return bool(_load() and _token())


def state() -> dict:
    """What the page may know: never the token."""
    now = _load()
    return {"ready": bool(now) and bool(_token()), "who": now.get("who", "")}


# ---- talking to Telegram ----------------------------------------------------

def _call(token: str, method: str, params: dict | None = None, timeout: float = 12) -> dict:
    url = f"{API}{token}/{method}" + ("?" + urlencode(params) if params else "")
    request = urllib.request.Request(url, headers={"User-Agent": "Hika/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as r:
            answer = json.load(r)
    except urllib.error.HTTPError as e:
        e.close()
        if e.code in (401, 404):
            raise TelegramError("Telegram didn't accept that bot token. Copy it again from @BotFather.") from e
        if e.code == 429:
            raise TelegramError("Telegram is busy. Wait a minute and try again.") from e
        raise TelegramError(f"Telegram refused the request (error {e.code}).") from e
    except (OSError, ValueError) as e:
        raise TelegramError("Can't reach Telegram. Check your internet connection.") from e
    if not answer.get("ok"):
        raise TelegramError("Telegram didn't accept that. " + str(answer.get("description", "")).strip()[:120])
    return answer


def _latest_private_chat(updates: list) -> int | None:
    for update in reversed(updates):
        message = update.get("message") or update.get("edited_message") or {}
        chat = message.get("chat") or {}
        if chat.get("type") == "private" and isinstance(chat.get("id"), int):
            return chat["id"]
    return None


def save(token) -> dict:
    """Checks the token, finds the chat that messaged the bot, and keeps it."""
    token = token.strip() if isinstance(token, str) else ""
    if not TOKEN.fullmatch(token):
        raise TelegramError("That isn't a bot token. It looks like 123456789:ABCdef... from @BotFather.")
    me = _call(token, "getMe")["result"]
    who = "@" + str(me.get("username") or "bot")
    chat = _latest_private_chat(_call(token, "getUpdates", {"limit": 20})["result"])
    if chat is None:
        raise TelegramError(f"Open Telegram, send {who} any message, then set it up again. "
                            "(That's how it learns which chat is yours.)")
    _keep(token)
    SAVED.parent.mkdir(parents=True, exist_ok=True)
    SAVED.write_text(json.dumps({"chat": chat, "who": who}, indent=2))
    return state()


def remove() -> dict:
    _keep("")
    try:
        SAVED.unlink()
    except OSError:
        pass
    return state()


def send(text: str) -> None:
    now = _load()
    token = _token()
    if not now or not token:
        raise TelegramError("Set up Telegram in Settings first, then I can message you there.")
    _call(token, "sendMessage", {"chat_id": now["chat"], "text": (text or " ")[:LONGEST]})
