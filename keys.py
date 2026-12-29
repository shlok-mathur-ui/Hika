"""Optional: let an AI app the person has a key for answer instead of the free one.

Without a key nothing changes. Keys are kept in the system's password store, sent only to the
service they belong to, and never handed back to the page. The choice of app and model is in
~/.local/share/jarvis/ai.json.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from pathlib import Path

SAVED = Path.home() / ".local/share/jarvis/ai.json"
# prefer: which model to start with, the newest that fits the first pattern that fits any.
APPS = {
    "claude": {"name": "Claude", "url": "https://api.anthropic.com/v1", "get": "platform.claude.com",
               "prefer": (r"claude-opus-5-6", r"claude-opus-\d.*", r"claude-.*")},
    "chatgpt": {"name": "ChatGPT", "url": "https://api.openai.com/v1", "get": "platform.openai.com",
                "prefer": (r"gpt-\d[\d.]*-mini", r"gpt-\d[\d.]*", r"gpt-.*")},
    "gemini": {"name": "Gemini", "url": "https://generativelanguage.googleapis.com/v1beta/openai", "get": "aistudio.google.com",
               "prefer": (r"gemini-[\d.]+-flash", r"gemini-.*flash.*", r"gemini-.*")},
    "groq": {"name": "Groq", "url": "https://api.groq.com/openai/v1", "get": "console.groq.com",
             "prefer": (r"llama-.*70b.*", r"llama-.*")},
    "openrouter": {"name": "OpenRouter", "url": "https://openrouter.ai/api/v1", "get": "openrouter.ai",
                   "prefer": (r"openrouter/auto",)},
    "mistral": {"name": "Mistral", "url": "https://api.mistral.ai/v1", "get": "console.mistral.ai",
                "prefer": (r"mistral-small-latest", r"mistral-.*latest")},
}
NOT_CHAT = re.compile(r"embed|whisper|tts|audio|image|moderation|dall-e|realtime|guard|transcri|sora|veo|imagen|aqa"
                      r"|search|ocr|live|instruct$|babbage|davinci|robotics|lyria|computer-use", re.I)
LONGEST_REPLY = 16_000


class AppError(Exception):
    """A problem worth showing to the person, in plain words."""


# ---- where the keys are -----------------------------------------------------

def _store():
    try:
        import gi
        gi.require_version("Secret", "1")
        from gi.repository import Secret
    except (ImportError, ValueError) as e:
        raise AppError("This computer has no password store to keep the key in.") from e
    return Secret, Secret.Schema.new("local.hika.key", Secret.SchemaFlags.NONE,
                                     {"for": Secret.SchemaAttributeType.STRING})


def _key(app: str) -> str:
    try:
        Secret, schema = _store()
        return Secret.password_lookup_sync(schema, {"for": app}, None) or ""
    except Exception:         # locked, missing or refused
        return ""


def _keep(app: str, key: str) -> None:
    Secret, schema = _store()
    try:
        if key:
            Secret.password_store_sync(schema, {"for": app}, Secret.COLLECTION_DEFAULT,
                                       f"Hika: {APPS[app]['name']} key", key, None)
        else:
            Secret.password_clear_sync(schema, {"for": app}, None)
    except Exception as e:
        raise AppError("The password store didn't accept the change.") from e


# ---- which app answers ------------------------------------------------------

def _load() -> dict:
    """{"app": the chosen one or "", "saved": {app: {"model": ..., "models": [...]}}}"""
    try:
        raw = json.loads(SAVED.read_text())
        saved = {a: {"model": str(s["model"]), "models": [str(m) for m in s["models"]]}
                 for a, s in raw["saved"].items() if a in APPS}
        return {"app": raw["app"] if raw["app"] in saved else "", "saved": saved}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {"app": "", "saved": {}}


def _write(new: dict) -> dict:
    SAVED.parent.mkdir(parents=True, exist_ok=True)
    SAVED.write_text(json.dumps(new, indent=2))
    return state()


def state() -> dict:
    """What the page may know: never a key."""
    now = _load()
    return {"app": now["app"], "apps": [
        {"id": a, "name": s["name"], "get": s["get"], "saved": a in now["saved"],
         "model": now["saved"].get(a, {}).get("model", ""), "models": now["saved"].get(a, {}).get("models", [])}
        for a, s in APPS.items()]}


def chosen() -> tuple[str, str]:
    """(app, model), or ("", "") when the free AI answers."""
    now = _load()
    return (now["app"], now["saved"][now["app"]]["model"]) if now["app"] else ("", "")


def _app(app) -> str:
    if not isinstance(app, str) or app not in APPS:
        raise AppError("Choose an app first.")
    return app


def save(app, key) -> dict:
    """Tries the key, keeps it, and lets that app answer from now on."""
    app, key = _app(app), key.strip() if isinstance(key, str) else ""
    if not re.fullmatch(r"[\x21-\x7e]{8,400}", key):
        raise AppError("That doesn't look like a key. Copy it again, without spaces.")
    models = _models(app, key)
    _keep(app, key)
    now = _load()
    now["saved"][app] = {"model": _first(app, models), "models": models}
    return _write(now | {"app": app})


def choose(app, model=None) -> dict:
    """Another app whose key is saved, another of its models, or "" for the free AI."""
    now = _load()
    if app == "":
        return _write(now | {"app": ""})
    app = _app(app)
    if app not in now["saved"]:
        raise AppError(f"Add your {APPS[app]['name']} key first.")
    if model is not None:
        if model not in now["saved"][app]["models"]:
            raise AppError("That model isn't on the list.")
        now["saved"][app]["model"] = model
    return _write(now | {"app": app})


def remove(app) -> dict:
    app = _app(app)
    _keep(app, "")
    now = _load()
    now["saved"].pop(app, None)
    return _write(now | {"app": "" if now["app"] == app else now["app"]})


# ---- talking to it ----------------------------------------------------------

def _open(app: str, key: str, path: str, body: dict | None = None, timeout: float = 20):
    headers = {"User-Agent": "desktop-chat/1.0", "Content-Type": "application/json"}
    headers |= ({"x-api-key": key, "anthropic-version": "2023-06-01"} if app == "claude"
                else {"Authorization": f"Bearer {key}"})
    name = APPS[app]["name"]
    request = urllib.request.Request(APPS[app]["url"] + path, json.dumps(body).encode() if body else None, headers)
    try:
        return urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.HTTPError as e:
        with e:
            said = e.read(3000).decode("utf-8", "replace").lower()
        if e.code in (401, 403) or "api key" in said or "api_key" in said:
            raise AppError(f"{name} didn't accept the key. Check it in Settings.") from None
        if e.code == 402 or "credit" in said or "quota" in said or "billing" in said:
            raise AppError(f"Your {name} account has no credit left, or reached its limit.") from None
        if e.code == 429:
            raise AppError(f"{name} is getting too many requests. Wait a moment and try again.") from None
        if e.code == 404:
            raise AppError(f"{name} doesn't offer that model any more. Choose another in Settings.") from None
        raise AppError(f"{name} had a problem (error {e.code}). Try again soon.") from None
    except OSError:
        raise AppError(f"Can't reach {name}. Check your internet connection.") from None


def _models(app: str, key: str) -> list[str]:
    if app == "openrouter":                  # its list is public, so it doesn't prove the key
        _open(app, key, "/key").close()
    try:
        with _open(app, key, "/models" + ("?limit=100" if app == "claude" else "")) as r:
            found = [str(m["id"]).removeprefix("models/") for m in json.load(r)["data"]]
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise AppError(f"{APPS[app]['name']} sent something that couldn't be read. Try again.") from e
    found = sorted({m for m in found if not NOT_CHAT.search(m)})
    if not found:
        raise AppError(f"{APPS[app]['name']} offers no chat model for this key.")
    return found[:400]


def _first(app: str, models: list[str]) -> str:
    age = lambda m: [int(n) for n in re.findall(r"\d+", m)]
    for pattern in APPS[app]["prefer"]:
        if fits := [m for m in models if re.fullmatch(pattern, m)]:
            return max(fits, key=age)
    return models[0]


def ask(app: str, model: str, messages: list[dict]):
    """Yields the reply as it comes."""
    name, key = APPS[app]["name"], _key(app)
    if not key:
        raise AppError(f"Your {name} key can't be read. Unlock the password store, or add the key again in Settings.")
    if app == "claude":
        body = {"model": model, "max_tokens": LONGEST_REPLY, "stream": True,
                "system": "\n\n".join(m["content"] for m in messages if m["role"] == "system"),
                "messages": [m for m in messages if m["role"] != "system"]}
        if re.match(r"claude-(?:opus|sonnet|haiku|fable|mythos)-5", model):
            body["output_config"] = {"effort": "low"}       # short spoken answers, so quick matters most
        path = "/messages"
    else:
        body, path = {"model": model, "messages": messages, "stream": True}, "/chat/completions"
    try:
        with _open(app, key, path, body, 90) as r:
            for raw in r:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:") or line[5:].strip() == "[DONE]":
                    continue
                part = json.loads(line[5:])
                if part.get("error"):
                    raise AppError(f"{name} stopped in the middle. Try again.")
                if app == "claude":
                    delta = part.get("delta") or {}
                    if delta.get("stop_reason") == "refusal":
                        raise AppError("Claude can't help with that one.")
                    text = delta.get("text") if delta.get("type") == "text_delta" else ""
                else:
                    text = "".join((c.get("delta") or {}).get("content") or "" for c in part.get("choices") or [])
                if text:
                    yield text
    except (OSError, ValueError) as e:
        raise AppError(f"The connection to {name} dropped. Try again.") from e
