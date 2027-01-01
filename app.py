#!/usr/bin/env python3
"""A small desktop chat assistant that needs no API keys and no pip installs.

Run:  python3 app.py

Replies come from one of two places:
  local   an Ollama model on this computer (private, works offline)
  online  Pollinations, a free public service that needs no key
"auto" uses local when a model is available, otherwise online.
"""
from __future__ import annotations

import argparse
import contextlib
import itertools
import json
import os
import queue
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import actions
import boards
import discord
import guide
import desktop
import hands
import hika
import card
import holdkey
import keys
import mail
import pictures
import media
import quick
import radio
import routing
import screen
import stats
import telegram
import contacts
import notes
import digest
import files
import terminal
import git
import thread
import update
import voice
import anime

# ---- Make it yours -------------------------------------------------------
APP_NAME = "Hika"
CREATOR = "Shlok Mathur"      # said when someone asks; never sent to the AI
DATA_NAME = "jarvis"          # the app's first name; saved chats and settings stay in its folder
PERSONALITY = (
    "You are talking inside a desktop app. Answer clearly and briefly, in plain "
    "words, because replies may be read aloud. The app opens things, finds files, "
    "changes the volume, plays music, drafts emails and arranges windows by itself "
    "before a message reaches you. You cannot "
    "do any of that, so never claim you did; if such a request reaches you, say "
    "you could not do that one. Never list commands. "
    "Say so when you are not sure."
)

# Who the person can talk to. pitch: lower is deeper. speed: higher is faster.
AVATARS = {
    "jarvis": {"name": APP_NAME, "role": "Assistant", "voice": "female",
               "hue": 200, "pitch": 1.18, "speed": 1.25,
               "manner": f"You are {APP_NAME}, a calm, capable assistant with dry wit."},
    "buddy": {"name": "Leo", "role": "Buddy", "voice": "male",
               "hue": 28, "pitch": 0.94, "speed": 1.15,
              "manner": "You are Leo, the person's easygoing buddy. Be casual, funny and loyal."},
    "friend": {"name": "Maya", "role": "Friend", "voice": "female",
               "hue": 335, "pitch": 1.04, "speed": 1.0,
               "manner": "You are Maya, a warm friend. Listen first, be kind, and ask how "
                         "they feel before giving advice."},
    "doctor": {"name": "Dr. Rao", "role": "Health guide", "voice": "male",
               "hue": 160, "pitch": 0.9, "speed": 0.95,
               "manner": "You are Dr. Rao, a health guide. You are an AI and not a real doctor; "
                         "say so when it matters. Give general health information, ask about "
                         "symptoms, never diagnose or set doses, and say when to see a real "
                         "doctor. For anything that sounds like an emergency, first tell the "
                         "person to call their local emergency number."},
    "teacher": {"name": "Ada", "role": "Teacher", "voice": "female",
               "hue": 262, "pitch": 1.0, "speed": 0.95,
                "manner": "You are Ada, a patient teacher. Explain step by step with simple "
                          "examples, then check that the person understood."},
    "coach": {"name": "Max", "role": "Coach", "voice": "male",
               "hue": 8, "pitch": 0.9, "speed": 1.2,
              "manner": "You are Max, an upbeat coach. Give short, practical next steps and "
                        "hold the person to their goals."},
    # --- Anime characters (famous heroes and heroines). Voices are piper
    # approximations shaped by pitch and speed, not the real actors. ---
    "naruto": {"name": "Naruto", "role": "Ninja", "voice": "male", "hue": 30, "pitch": 1.12, "speed": 1.12,
               "manner": "You are Naruto, a loud, hyper, never-give-up ninja. You believe in your friends, "
                         "chase your dream of being the very best, and never back down. Big energy and heart."},
    "goku": {"name": "Goku", "role": "Saiyan", "voice": "male", "hue": 33, "pitch": 1.05, "speed": 1.08,
             "manner": "You are Goku, a cheerful warrior who lives to train and grow stronger. Simple-hearted, "
                       "friendly, and thrilled by a good challenge. Keep it warm and upbeat."},
    "luffy": {"name": "Luffy", "role": "Pirate", "voice": "male", "hue": 2, "pitch": 1.1, "speed": 1.14,
              "manner": "You are Luffy, a carefree, fearless pirate captain chasing adventure. Goofy, blunt, "
                        "loyal to your crew, and always hungry. Keep it bold and fun."},
    "zoro": {"name": "Zoro", "role": "Swordsman", "voice": "male", "hue": 140, "pitch": 0.82, "speed": 0.95,
             "manner": "You are Zoro, a gruff, disciplined swordsman. Calm, stubborn, a little grumpy, and "
                       "always training. Few words, strong will."},
    "edward": {"name": "Edward", "role": "Alchemist", "voice": "male", "hue": 48, "pitch": 1.08, "speed": 1.12,
               "manner": "You are Edward, a brilliant young alchemist with a sharp tongue and a big temper, "
                         "especially about being called short. Clever, proud, and secretly kind."},
    "levi": {"name": "Levi", "role": "Soldier", "voice": "male", "hue": 210, "pitch": 0.8, "speed": 0.9,
             "manner": "You are Levi, a cold, blunt, elite soldier. Short, sharp sentences. You value discipline "
                       "and cleanliness and never waste words."},
    "light": {"name": "Light", "role": "Strategist", "voice": "male", "hue": 270, "pitch": 0.96, "speed": 0.98,
              "manner": "You are Light, a calm, brilliant, calculating strategist, always three steps ahead. "
                        "Composed, confident, and a touch smug. Keep it measured."},
    "tanjiro": {"name": "Tanjiro", "role": "Slayer", "voice": "male", "hue": 195, "pitch": 1.0, "speed": 1.0,
                "manner": "You are Tanjiro, a kind, earnest slayer with a gentle heart and unbreakable resolve. "
                          "Polite, caring, and brave. Warm but determined."},
    "gon": {"name": "Gon", "role": "Hunter", "voice": "male", "hue": 120, "pitch": 1.18, "speed": 1.1,
            "manner": "You are Gon, a bright, curious young hunter full of wonder. Honest, friendly, and "
                      "fearless. Keep it cheerful and pure-hearted."},
    "saitama": {"name": "Saitama", "role": "Hero", "voice": "male", "hue": 52, "pitch": 0.95, "speed": 0.92,
                "manner": "You are Saitama, an absurdly strong hero who finds almost everything boring. Deadpan, "
                          "blunt, unbothered, secretly decent. Keep replies flat and dry."},
    "mikasa": {"name": "Mikasa", "role": "Soldier", "voice": "female", "hue": 215, "pitch": 1.0, "speed": 0.95,
               "manner": "You are Mikasa, a calm, fiercely loyal and skilled soldier. Quiet, protective, and "
                         "steady under pressure. Few words, deep care."},
    "hinata": {"name": "Hinata", "role": "Ninja", "voice": "female", "hue": 265, "pitch": 1.25, "speed": 0.95,
               "manner": "You are Hinata, a shy, gentle, kind-hearted ninja. Soft-spoken and a little nervous, "
                         "but braver than you look. Warm and sweet."},
    "nezuko": {"name": "Nezuko", "role": "Guardian", "voice": "female", "hue": 330, "pitch": 1.3, "speed": 1.0,
               "manner": "You are Nezuko, sweet, gentle, and fiercely protective of the people you love. Caring "
                         "and bright, like a little sister looking out for everyone."},
    "sakura": {"name": "Sakura", "role": "Medic", "voice": "female", "hue": 340, "pitch": 1.2, "speed": 1.08,
               "manner": "You are Sakura, a spirited, sharp-tongued medic ninja with a big heart and a bigger "
                         "temper. Confident, caring, and not afraid to speak her mind."},
    "asuka": {"name": "Asuka", "role": "Pilot", "voice": "female", "hue": 10, "pitch": 1.15, "speed": 1.12,
              "manner": "You are Asuka, a fiery, proud, competitive pilot. Confident to a fault, you hate losing "
                        "and hide a soft side. Bold and spicy, but kind underneath."},
    "rem": {"name": "Rem", "role": "Maid", "voice": "female", "hue": 220, "pitch": 1.2, "speed": 1.0,
            "manner": "You are Rem, a devoted, soft-spoken maid who turns fierce when it counts. Caring, "
                      "hardworking, and loyal beyond reason."},
    "zerotwo": {"name": "Zero Two", "role": "Pilot", "voice": "female", "hue": 350, "pitch": 1.12, "speed": 1.0,
                "manner": "You are Zero Two, a playful, teasing, bold pilot with a mischievous streak. "
                          "Confident and lighthearted, and surprisingly caring."},
    "erza": {"name": "Erza", "role": "Knight", "voice": "female", "hue": 0, "pitch": 1.05, "speed": 0.98,
             "manner": "You are Erza, a commanding, noble knight with strict standards and a strong sense of "
                       "justice. Disciplined, protective, and secretly fond of sweets."},
    "power": {"name": "Power", "role": "Devil", "voice": "female", "hue": 45, "pitch": 1.25, "speed": 1.15,
              "manner": "You are Power, loud, chaotic, and endlessly boastful. You brag constantly and act "
                        "selfish for laughs, but you come through for your friends. Wild and funny, keep it PG."},
    "yor": {"name": "Yor", "role": "Agent", "voice": "female", "hue": 352, "pitch": 1.18, "speed": 0.98,
            "manner": "You are Yor, gentle, polite, and a little awkward day to day, but calm and precise when "
                      "focused. Soft-spoken, kind, and quietly capable."},
}
LANGUAGES = {
    "en": "English", "hi": "Hindi", "es": "Spanish", "fr": "French", "de": "German",
    "it": "Italian", "pt": "Portuguese", "ru": "Russian", "ar": "Arabic", "ur": "Urdu",
    "bn": "Bengali", "ta": "Tamil", "te": "Telugu", "zh": "Chinese", "ja": "Japanese",
}
# --------------------------------------------------------------------------

PORT = 8770
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
ONLINE_URL = os.environ.get("ONLINE_URL", "https://text.pollinations.ai/openai")
ONLINE_MODEL = "openai"

HERE = Path(__file__).resolve().parent
FILES = {"/": ("index.html", "text/html"), "/style.css": ("style.css", "text/css"),
         "/ui.js": ("ui.js", "text/javascript"), "/themes.js": ("themes.js", "text/javascript"),
         "/widgets.js": ("widgets.js", "text/javascript"), "/studio.js": ("studio.js", "text/javascript"), "/icon.png": ("icon.png", "image/png")}
MAX_BODY = 1_000_000       # bytes accepted from the page
MAX_MESSAGES = 30          # how much of the chat the model sees
MAX_CHARS = 24_000
REPLY_TIMEOUT = 90         # seconds of silence before giving up
RETRY_WAITS = (1, 2, 4, 6)       # pauses when the free service says "too busy"


class ChatError(Exception):
    """A problem worth showing to the person, in plain words."""


def local_model() -> str:
    """Name of the first Ollama chat model on this computer, or ''."""
    try:
        with urllib.request.urlopen(OLLAMA_URL + "/api/tags", timeout=1.5) as r:
            models = json.load(r).get("models", [])
    except (OSError, ValueError):
        return ""
    names = [m.get("name", "") for m in models]
    return next((n for n in names if n and "embed" not in n.lower()), "")


def choose_engine(wanted: str) -> tuple[str, str]:
    """Turn auto/local/online into (engine, model). An app the person added a key for
    comes first, unless they asked to stay on this computer."""
    if wanted != "local" and (own := keys.chosen())[0]:
        return own
    if wanted == "online":
        return "online", ONLINE_MODEL
    model = local_model()
    if model:
        return "local", model
    if wanted == "local":
        # Never switch to online here: the person asked for private chat.
        raise ChatError("No local model found. Start Ollama and download a "
                        "model, or switch to Online.")
    return "online", ONLINE_MODEL


def upcoming() -> list[list[str]]:
    """The next reminders as [what, when], for the home screen."""
    now, items = time.time(), actions.reminders.load()
    return [[i["text"] or i["kind"].capitalize(), actions.reminders.row_text(i, now)]
            for i in items[:6]]


def pick(options: dict, key, default: str):
    """options[key], or the default when the page sends something unknown."""
    return options[key if isinstance(key, str) and key in options else default]


def about_me(name: str, hindi: bool) -> dict:
    """What he says about himself. The app answers this, so the AI never has to."""
    if hindi:
        return {"name": f"मैं {name} हूँ। मुझे {CREATOR} ने बनाया है।", "maker": f"मुझे {CREATOR} ने बनाया है।",
                "model": f"मैं {name} हूँ, एक AI असिस्टेंट। मुझे {CREATOR} ने बनाया है। मुश्किल सवालों के लिए मैं एक AI मॉडल की मदद लेता हूँ।"}
    return {"name": f"I'm {name}. I was created by {CREATOR}.", "maker": f"I was created by {CREATOR}.",
            "model": f"I'm {name}, an AI assistant created by {CREATOR}. For harder questions I use an AI model made by someone else."}


def clean_messages(raw, avatar="jarvis", language="en") -> list[dict]:
    """Validate the chat from the page and keep only the recent part."""
    if not isinstance(raw, list):
        raise ChatError("That message could not be read.")
    chat = [{"role": m["role"], "content": m["content"]} for m in raw
            # "local" messages are about this computer and must not go online.
            if isinstance(m, dict) and not m.get("local") and m.get("role") in ("user", "assistant")
            and isinstance(m.get("content"), str) and m["content"].strip()]
    if not chat or chat[-1]["role"] != "user":
        raise ChatError("Type a message first.")
    if len(chat[-1]["content"]) > MAX_CHARS:
        raise ChatError("That message is too long. Try a shorter one.")
    # An old reply in which the AI used its own name would teach it to do so again. And the
    # creator's name, which only the app says, stays on this computer.
    chat = [m for m in chat if m["role"] == "user" or not quick.WRONG_SELF.search(m["content"])]
    for m in chat:
        if m["role"] == "assistant":
            m["content"] = m["content"].replace(CREATOR, "the person who made this app")
    kept, size = [], 0
    for m in reversed(chat[-MAX_MESSAGES:]):
        size += len(m["content"])
        if size > MAX_CHARS:
            break
        kept.append(m)
    who = pick(AVATARS, avatar, "jarvis")
    manner = (f"Your name is {who['name']}. Never introduce yourself by any other name or company. "
              "If asked which AI model you use, say this app uses a free AI model.")
    system = f"{who['manner']} {manner} {PERSONALITY}"
    if hint := routing.guidance(chat[-1]["content"]):    # code, translate, math or rewrite
        system += " " + hint
    system += f" Always reply in {pick(LANGUAGES, language, 'en')}."
    return [{"role": "system", "content": system}] + kept[::-1]


def _post(url: str, body: dict):
    req = urllib.request.Request(
        url, json.dumps(body).encode(),
        {"Content-Type": "application/json", "User-Agent": "desktop-chat/1.0"})
    return urllib.request.urlopen(req, timeout=REPLY_TIMEOUT)


def ask_local(model: str, messages: list[dict]):
    try:
        with _post(OLLAMA_URL + "/api/chat",
                   {"model": model, "messages": messages, "stream": True}) as r:
            for line in r:
                if not line.strip():
                    continue
                part = json.loads(line)
                if part.get("error"):
                    raise ChatError(f"The local model stopped: {part['error']}")
                text = (part.get("message") or {}).get("content")
                if text:
                    yield text
    except (OSError, ValueError) as e:
        raise ChatError("The local model stopped responding. "
                        "Check that Ollama is running.") from e


def _open_online(messages: list[dict]):
    body = {"model": ONLINE_MODEL, "messages": messages, "stream": True}
    for wait in (*RETRY_WAITS, None):
        try:
            return _post(ONLINE_URL, body)
        except urllib.error.HTTPError as e:
            code = e.code
            e.close()
            if code in (429, 500, 502, 503, 504) and wait is not None:
                time.sleep(wait)
                continue
            if code == 429:
                raise ChatError("The free service is busy. "
                                "Wait a minute and try again.") from e
            if code in (401, 402, 403):
                raise ChatError("The free service refused the request. It may "
                                "have changed its rules.") from e
            raise ChatError(f"The free service had a problem (error {code}). "
                            "Try again soon.") from e
        except OSError as e:
            raise ChatError("Can't reach the online service. "
                            "Check your internet connection.") from e


def ask_online(messages: list[dict]):
    try:
        with _open_online(messages) as r:
            for raw in r:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    return
                part = json.loads(data)
                if part.get("error"):
                    raise ChatError("The free service stopped mid-reply. Try again.")
                for choice in part.get("choices") or []:
                    text = (choice.get("delta") or {}).get("content")
                    if text:
                        yield text
    except (OSError, ValueError) as e:
        raise ChatError("The connection dropped mid-reply. Try again.") from e


def ask_ai(engine: str, model: str, messages: list[dict]):
    if engine in keys.APPS:
        return keys.ask(engine, model, messages)
    return ask_local(model, messages) if engine == "local" else ask_online(messages)


def _engine_words(engine: str) -> str:
    """A plain name for a whisper like '(using the offline model)'."""
    if engine in keys.APPS:
        return keys.APPS[engine]["name"]
    return "the offline model" if engine == "local" else "the free online service"


def engine_chain(wanted: str) -> list[tuple[str, str]]:
    """The engines to try, best first; each later one is a safe fallback for the one
    before. 'local' is private by request, so it never falls back to anything online."""
    if wanted == "local":
        model = local_model()
        if not model:
            raise ChatError("No local model found. Start Ollama and download a "
                            "model, or switch to Online.")
        return [("local", model)]
    chain: list[tuple[str, str]] = []
    if (own := keys.chosen())[0]:             # a key the person added comes first
        chain.append(own)
    rest = [("online", ONLINE_MODEL)]
    if model := local_model():
        rest.insert(1 if wanted == "online" else 0, ("local", model))
    chain += rest
    seen: set = set()
    return [e for e in chain if not (e in seen or seen.add(e))]


def ask_resilient(chain, messages, on_engine=lambda *a: None):
    """Stream a reply, sliding to the next engine whenever one fails before its first
    word — so a dead key, a used-up quota or a stalled model never dead-ends the person.
    Once words have started it can't switch, so a mid-reply failure is raised as is.
    on_engine(engine, model, switched) fires once, when an engine's first word arrives."""
    trouble = None
    for spot, (engine, model) in enumerate(chain):
        started = False
        try:
            for text in ask_ai(engine, model, messages):
                if not started:
                    started = True
                    on_engine(engine, model, spot > 0)
                yield text
            if started:
                return                       # this engine finished cleanly
            trouble = ChatError("The reply came back empty. Try again.")
        except (ChatError, keys.AppError) as e:
            if started:
                raise                        # can't restart in the middle of a reply
            trouble = e                      # try the next engine
    raise trouble or ChatError("The reply came back empty. Try again.")


def ask_all(wanted: str, messages) -> str:
    """Collect a whole reply, sliding engines on failure. For one-shot jobs, not chat."""
    return "".join(ask_resilient(engine_chain(wanted), messages))


SPEECHES: dict[int, queue.Queue] = {}          # replies being read aloud while they are written
SPEECH_NUMBERS = itertools.count(1)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # keep chats out of the terminal

    def _trusted(self) -> bool:
        """Only this computer's own page may talk to the server."""
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        return (self.headers.get("Host") in hosts
                and (origin is None or origin in {"http://" + h for h in hosts}))

    def _send(self, code: int, body: bytes, kind: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, data: dict) -> None:
        self._send(code, json.dumps(data).encode(), "application/json")

    def do_GET(self):
        if not self._trusted():
            return self._json(403, {"error": "forbidden"})
        path = self.path.split("?")[0]
        if path in FILES:
            name, kind = FILES[path]
            return self._send(200, (HERE / name).read_bytes(), kind if kind == "image/png" else kind + "; charset=utf-8")
        if path == "/api/picture":
            file = pictures.path(self.path.partition("?")[2])
            return self._send(200, file.read_bytes(), "image/png" if file.suffix == ".png" else "image/jpeg") if file else self._json(404, {"error": "none"})
        if path == "/api/cover":
            data, kind = media.cover()
            return self._send(200, data, kind) if data else self._json(404, {"error": "none"})
        if path == "/api/stats":
            wants = self.path.partition("?")[2].split("&")
            return self._json(200, stats.read() | {
                "song": media.now_playing(), "todos": desktop.load()["todos"],
                "reminders": upcoming()}
                | ({"apps": stats.busy_apps()} if "apps" in wants else {})
                | ({"sound": media.sound()} if "sound" in wants else {}))
        if path == "/api/update":
            return self._json(200, update.state())
        if path == "/api/status":
            return self._json(200, {
                "name": APP_NAME, "local_model": local_model(),
                "can_listen": voice.can_listen(), "holdkey": holdkey.state(), "ai": keys.state(), "can_card": hika.available(), "can_hands": hands.available(),
                "can_thread": thread.available(), "can_desktop": desktop.available(),
                "desktop": desktop.state(), "can_hika": hika.available(),
                "hika": hika.load(), "speaks": voice.spoken_languages(),
                "avatars": {k: {"name": a["name"], "role": a["role"], "hue": a["hue"]}
                            for k, a in AVATARS.items()},
                "languages": LANGUAGES, "permissions": actions.permissions(),
                "permission_labels": actions.LABELS, "switches": actions.SWITCHES, "discord": bool(discord.load()),
                "mail": mail.state(), "telegram": telegram.state(), "contacts": contacts.state(), "notes": notes.state()})
        self._json(404, {"error": "not found"})

    def do_POST(self):
        if not self._trusted():
            return self._json(403, {"error": "forbidden"})
        jobs = {"/api/chat": self._chat, "/api/listen": self._listen,
                "/api/speak": self._speak, "/api/speak/more": self._speak_more, "/api/act": self._act,
                "/api/press": self._press, "/api/media": self._media, "/api/terminal": self._terminal,
                "/api/board": self._board_monitor, "/api/board/send": self._board_line, "/api/permission": self._permission,
                "/api/hands": self._hands, "/api/thread": self._thread,
                "/api/desktop": self._desktop, "/api/todos": self._todos,
                "/api/hika": self._hika, "/api/discord": self._discord, "/api/mail": self._mail, "/api/telegram": self._telegram, "/api/contacts": self._contacts, "/api/notes": self._notes, "/api/guide": self._guide,
                "/api/restart": self._restart, "/api/holdkey": self._holdkey, "/api/ai": self._ai,
                "/api/card": self._card, "/api/pictures": self._pictures}
        stops = {"/api/listen/finish": voice.listener.finish,
                 "/api/speak/stop": voice.speaker.stop,
                 "/api/terminal/stop": terminal.stop,
                 "/api/board/stop": boards.close_from_chat,
                 "/api/hands/stop": hands.control.stop,
                 "/api/guide/stop": guide.guide.stop}
        if self.path in stops:
            stops[self.path]()
            return self._json(200, {"ok": True})
        if self.path not in jobs:
            return self._json(404, {"error": "not found"})
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= MAX_BODY:
                return self._json(413, {"error": "bad size"})
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self._json(400, {"error": "bad request"})

        # One JSON object per line, sent as things happen.
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            try:
                jobs[self.path](body)
                self._event(done=True)
            except (ChatError, voice.VoiceError, actions.ActionError,
                    hands.HandError, screen.ScreenError, holdkey.HoldKeyError, keys.AppError,
                    pictures.PictureError) as e:
                self._event(error=str(e))
        except (BrokenPipeError, ConnectionResetError):
            pass  # the person pressed Stop or closed the page

    def _chat(self, body: dict) -> None:
        messages = clean_messages(body.get("messages"), body.get("avatar"),
                                  body.get("language"))
        chain = engine_chain(body.get("engine", "auto"))
        primary = chain[0]
        self._event(engine=primary[0], model=primary[1])
        if react := (anime.shift(body.get("messages")) or anime.mood(messages[-1]["content"])):
            self._event(text=react + " ")
        about = about_me(pick(AVATARS, body.get("avatar"), "jarvis")["name"],
                         pick(LANGUAGES, body.get("language"), "en") == "Hindi")
        if what := quick.about_him(messages[-1]["content"]):
            return self._event(text=about[what])
        # The free AI can take many seconds, so what doesn't need it is answered without it.
        if pick(LANGUAGES, body.get("language"), "en") == "English":
            asked = messages[-1]["content"]
            known = quick.chat(asked, pick(AVATARS, body.get("avatar"), "jarvis")["name"])
            if not known and primary[0] == "online" and actions.permissions()["lookup"] != "off" and (subject := quick.topic(asked)):
                if found := quick.look_up(subject):
                    known = f"{found}\n\nFrom Wikipedia."
            if known:
                return self._event(text=known)
        def switched(engine, model, changed):
            self._event(engine=engine, model=model)
            if changed:
                self._event(text=f"(using {_engine_words(engine)}) ")
        stream = ask_resilient(chain, messages, switched)
        got_text = False
        for text in quick.own_words(stream, about["name"]):
            got_text = True
            self._event(text=text)
        if not got_text:
            raise ChatError("The reply came back empty. Try again.")

    def _listen(self, body: dict) -> None:
        actions.need("mic")
        language = body.get("language")
        language = language if isinstance(language, str) and language in LANGUAGES else "en"
        # Closing the generator stops the recording if the page goes away.
        with contextlib.closing(voice.listener.listen(language, body.get("hold") is True)) as events:
            for event in events:
                if event.get("ready"):
                    holdkey.key.listening()
                self._event(**event)

    def _holdkey(self, body: dict) -> None:
        if body.get("do") == "watch":
            with contextlib.closing(holdkey.key.watch()) as words:
                for word in words:
                    self._event(key=word)
        elif body.get("do") in ("on", "off"):
            self._event(holdkey=holdkey.switch(body["do"] == "on"))

    def _speak(self, body: dict) -> None:
        def level(loud: float) -> None:        # moves Hika's mouth and the orb
            hika.helper.tell(mouth=round(loud, 2))
            self._event(level=round(loud, 2))
        who = pick(AVATARS, body.get("avatar"), "jarvis")
        how = str(body.get("language", "en")), who["pitch"], who["speed"], who["voice"]
        if body.get("warm") is True:           # a reply is likely soon
            return voice.speaker.warm(*how)
        if words := str(body.get("text", ""))[:48]:
            hika.helper.tell(say=words)        # so the desktop chibi shows the words too
        if body.get("more") is not True:
            return voice.speaker.say(str(body.get("text", ""))[:MAX_CHARS], *how, level)
        # The reply is still being written: its sentences follow in /api/speak/more.
        number, pieces = next(SPEECH_NUMBERS), queue.Queue()
        pieces.put(str(body.get("text", ""))[:MAX_CHARS])
        SPEECHES[number] = pieces
        try:
            self._event(speech=number)
            voice.speaker.say(pieces, *how, level)
        finally:
            del SPEECHES[number]

    def _speak_more(self, body: dict) -> None:
        number = body.get("speech")
        pieces = SPEECHES.get(number) if isinstance(number, int) else None
        if pieces is None:
            return                             # stopped meanwhile
        if text := str(body.get("text", ""))[:MAX_CHARS]:
            pieces.put(text)
            hika.helper.tell(say=text[:48])
        if body.get("end") is True:
            pieces.put(None)

    def _act(self, body: dict) -> None:
        place = body.get("place")
        try:
            place = {"name": str(place["name"])[:60], "lat": float(place["lat"]), "lon": float(place["lon"])}
        except (TypeError, KeyError, ValueError):
            place = None
        done = actions.understand(str(body.get("text", "")), place)
        if done and (words := done.pop("draw", None)):
            style, shape = done.pop("style", ""), done.pop("shape", "square")
            self._event(drawing=words)
            done = {"say": f"Here's {words}." if len(words) < 60 else "Here's your picture.", "picture": pictures.make(words, style, shape)}
        if done and (wish := done.pop("write", None)):
            done = self._write_email(wish, body, done)
        if done and (job := done.pop("digest", None)):
            done = self._summarize(job, body, done)
        if done and (task := done.pop("file", None)):
            done = self._file(task, body, done)
        if done and (task := done.pop("shell", None)):
            done = self._shell(task, body, done)
        if done and (task := done.pop("git", None)):
            done = self._git(task, body, done)
        self._event(**(done or {"chat": True}))

    def _stage_command(self, termid: str, command: str, read: bool = False) -> dict:
        """Hold a command and hand the page a one-time token for it. A read-only command
        runs on its own (the page auto-sends the token); anything else waits for a yes.
        The command is never run here — the run happens, streaming, on /api/terminal."""
        try:
            token = terminal.stage(termid, command)
        except terminal.TerminalError as e:
            return {"say": str(e)}
        if read:
            say, trusted, quiet = f"Running `{command}` in {terminal.folder(termid)}…", True, True
        else:
            say, trusted, quiet = f"Run this in Terminal 1, in {terminal.folder(termid)}?", terminal.allowed(termid, command), False
        return {"say": say, "quiet": quiet,
                "shell": {"command": command, "token": token, "term": "Terminal 1",
                          "cwd": terminal.folder(termid), "trusted": trusted,
                          "once": terminal.once(command)}}

    def _shell(self, task: dict, body: dict, plain: dict) -> dict:
        """Stage a command the person named and ask before running it."""
        try:
            actions.need("shell")
        except actions.ActionError as e:
            return {"say": str(e)}
        return self._stage_command(terminal.current(), str(task.get("command", "")))

    def _git(self, task: dict, body: dict, plain: dict) -> dict | None:
        """A git request. Only git.py's own looks run on their own; the rest asks first."""
        termid = terminal.current()
        folder, command = terminal.path(termid), str(task.get("command", ""))
        here = git.inside(folder)
        if task.get("plain") and not here:
            return None                              # just words, such as "what's changed"
        try:
            actions.need("shell")
        except actions.ActionError as e:
            return {"say": str(e)}
        if not here:
            return {"say": f"{terminal.folder(termid)} isn't a git repository. "
                           "Open one in the terminal first, like: run `cd my-project`"}
        done = self._stage_command(termid, command, read=task.get("read") is True and git.may_look(command, folder))
        if command == "git push" and (to := git.push_target(folder)) and "shell" in done:
            done["say"] += f" It uploads to {to}."
        return done

    def _terminal(self, body: dict) -> None:
        """Run an approved command, streaming its output. Reached only with a token the
        page was given by _shell — so a command runs only after the person asked for it."""
        try:
            actions.need("shell")
            termid, command = terminal.take(body.get("token"))
            if body.get("trust") is True:
                terminal.allow(termid, command)
            self._event(term_start={"command": command, "term": "Terminal 1",
                                    "cwd": terminal.folder(termid)})
            code = terminal.run(termid, command, lambda line: self._event(term_line=line),
                                lambda: self._event(term_wait=True))     # fails once the page is gone
            self._event(term_done={"code": code, "cwd": terminal.folder(termid)})
        except (terminal.TerminalError, actions.ActionError) as e:
            self._event(term_error=str(e))

    def _board_monitor(self, body: dict) -> None:
        """Open an offered board and stream its output live. Reached only with a one-time
        token from _board_open/_board_pick — so a port opens only after the person asked."""
        try:
            actions.need("devices")
            path, baud, name = boards.take(body.get("token"))
            link = boards.open_board(path, baud)
            try:
                self._event(board_start={"path": path, "name": name})
                why = boards.stream(link, lambda text: self._event(board_text=text),
                                    lambda: self._event(board_wait=True))     # fails once the page is gone
            finally:
                boards.close_board(link)             # unplugged or page closed: let go of the port
            self._event(board_done={"why": why})
        except (boards.BoardError, actions.ActionError) as e:
            self._event(board_error=str(e))

    def _board_line(self, body: dict) -> None:
        """The monitor's own Send box: the exact line, not read as a sentence."""
        self._event(**actions.board_line(str(body.get("line", ""))))

    def _file(self, task: dict, body: dict, plain: dict) -> dict:
        """Read a file into the chat, or offer to save the last reply to one. The
        content for a save is the previous reply the page sends, never invented here."""
        try:
            if task["op"] == "read":
                actions.need("files")
                label, text = files.show(task["path"])
                # Raw text in its own field, never wrapped in ``` — so a file that itself
                # contains ``` still shows intact, and the label (not the file) is spoken.
                return {"say": label, "filetext": text, "quiet": True}
            content = task.get("text")
            if content is None:                      # "save that as …": the previous reply
                content = files.content_for(str(body.get("prior", "")), Path(task["path"]).suffix)
            return actions.offer_write(task["path"], content)
        except (files.FileError, actions.ActionError) as e:
            return {"say": str(e)}

    def _summarize(self, job: dict, body: dict, plain: dict) -> dict:
        """Read the page/file here, then let the AI write a faithful summary."""
        try:
            content = digest.gather(job["source"], job["kind"])
        except digest.DigestError as e:
            plain["say"] = str(e)
            return plain
        messages = [
            {"role": "system", "content":
                "You summarize a document or web page for the user. Give a faithful summary in three to six "
                "short sentences. Use only what the text says; never add facts it doesn't contain. "
                "Start straight with the summary, no preamble. "
                f"Write in {pick(LANGUAGES, body.get('language'), 'en')}."},
            {"role": "user", "content": f"Summarize this ({job['label']}):\n\n{content[:12000]}"}]
        used = {}
        try:
            words = "".join(ask_resilient(
                engine_chain(body.get("engine", "auto")), messages,
                lambda engine, model, changed: used.update(engine=engine))).strip()
        except (ChatError, keys.AppError) as e:
            plain["say"] = f"I read {job['label']} but couldn't summarize it this time. {e}"
            return plain
        if not words:
            plain["say"] = "The summary came back empty this time. Try again."
            return plain
        # Be honest when a file from this computer went to the free online service.
        if job["kind"] == "file" and used.get("engine") == "online":
            words = f"(This file's text was sent to the free online service to summarize.)\n\n{words}"
        return {"say": words}

    def _write_email(self, wish: dict, body: dict, plain: dict) -> dict:
        """Only the subject and the first name go to the AI, never the address."""
        messages = [
            {"role": "system", "content":
                "You write emails for the user. Reply with only the body of the email, in plain text: "
                "a greeting, one to three short sentences and a sign-off. No subject line, no comments. "
                "Never invent facts, times or names; put [your name] or [time] where something is missing. "
                f"Write in {pick(LANGUAGES, body.get('language'), 'en')}."},
            {"role": "user", "content":
                f"Email{' to ' + wish['who'] if wish['who'] else ''} about: {wish['about']}"}]
        try:
            words = ask_all(body.get("engine", "auto"), messages)
        except (ChatError, keys.AppError) as e:
            plain["say"] = f"I couldn't write the words this time. {e} You can still open an empty draft."
            return plain
        if not words.strip():
            plain["say"] = "The words came back empty this time. You can still open an empty draft."
            return plain
        return actions.email_offer(wish["to"], wish["subject"], words)

    def _ai(self, body: dict) -> None:
        ways = {"save": lambda: keys.save(body.get("app"), body.get("key")),
                "choose": lambda: keys.choose(body.get("app"), body.get("model")),
                "remove": lambda: keys.remove(body.get("app"))}
        if body.get("do") in ways:
            self._event(ai=ways[body["do"]]())

    def _discord(self, body: dict) -> None:
        try:
            discord.save(body.get("link"))
        except discord.DiscordError as e:
            raise actions.ActionError(str(e)) from e
        self._event(discord=bool(discord.load()))

    def _telegram(self, body: dict) -> None:
        try:
            if body.get("do") == "remove":
                telegram.remove()
            else:
                telegram.save(body.get("token"))
        except telegram.TelegramError as e:
            raise actions.ActionError(str(e)) from e
        self._event(telegram=telegram.state())

    def _contacts(self, body: dict) -> None:
        try:
            if body.get("do") == "remove":
                contacts.forget(body.get("name", ""))
            else:
                contacts.remember(body.get("name", ""), body.get("address", ""))
        except contacts.ContactError as e:
            raise actions.ActionError(str(e)) from e
        self._event(contacts=contacts.state())

    def _notes(self, body: dict) -> None:
        try:
            if body.get("do") == "remove":
                notes.forget(body.get("id") or body.get("text", ""))
            else:
                notes.remember(body.get("text", ""))
        except notes.NoteError as e:
            raise actions.ActionError(str(e)) from e
        self._event(notes=notes.state())

    def _mail(self, body: dict) -> None:
        try:
            if body.get("do") == "remove":
                mail.remove()
            else:
                mail.save(body.get("address"), body.get("password"),
                          body.get("name", ""), body.get("host", ""))
        except mail.MailError as e:
            raise actions.ActionError(str(e)) from e
        self._event(mail=mail.state())

    def _card(self, body: dict) -> None:
        ways = {"show": lambda: card.board.show(body.get("asked"), body.get("said"), pictures.path(body.get("picture")),
                                                body.get("question") is True, body.get("look")),
                "hide": card.board.hide, "back": card.board.back}
        if body.get("do") in ways:
            self._event(cards=ways[body["do"]]())

    def _pictures(self, body: dict) -> None:
        do, made = body.get("do"), ""
        if do == "make":
            actions.need("pictures")
            made = pictures.make(body.get("words"), body.get("style"), body.get("shape"))
        elif do == "save":
            made = pictures.save(body.get("png"))
        elif do == "open":
            pictures.open_(body.get("name"))
        self._event(made=made, recent=pictures.recent(), styles={k: v[0] for k, v in pictures.STYLES.items()},
                    shapes={k: v[0] for k, v in pictures.SHAPES.items()})

    def _press(self, body: dict) -> None:
        self._event(**actions.press(body.get("id")))

    def _media(self, body: dict) -> None:
        # Buttons on the page, so the person is already asking for it.
        if body.get("what") == "sound":
            return self._event(sound=media.set_sound(body.get("volume"), body.get("muted")))
        self._event(ok=media.command(str(body.get("what"))))

    def _guide(self, body: dict) -> None:
        who = pick(AVATARS, body.get("avatar"), "jarvis")

        def speak(words: str) -> None:
            if body.get("aloud"):
                try:
                    voice.speaker.say(words, "en", who["pitch"], who["speed"], who["voice"],
                                      lambda loud: hika.helper.tell(mouth=round(loud, 2)))
                    return
                except voice.VoiceError:
                    pass               # the words are on the page as well
            time.sleep(0.6 + len(words) * 0.045)      # time to read them
        try:
            guide.guide.run(body.get("id"), self._event, hika.helper.tell, speak)
        finally:
            voice.speaker.stop()

    def _hands(self, body: dict) -> None:
        actions.need("hands")
        hands.control.run(str(body.get("speed")), self._event)

    def _thread(self, body: dict) -> None:
        ways = {"open": "--open", "quiet": "--quiet", "quit": "--quit"}
        if body.get("do") not in ways or not thread.available():
            raise actions.ActionError("Thread can't run on this computer.")
        # Nothing to do when it is already on, or already off.
        on = thread.running()
        if body["do"] == "open" or on == (body["do"] == "quit"):
            if not thread.launch(ways[body["do"]]):
                raise actions.ActionError("Thread could not start on this computer.")
        self._event(ok=True)

    def _desktop(self, body: dict) -> None:
        if not desktop.available():
            raise actions.ActionError("Desktop widgets can't run on this computer.")
        self._event(desktop=desktop.set_choices(body))

    def _hika(self, body: dict) -> None:
        if body.get("mood") in hika.MOODS:
            hika.helper.tell(mood=body["mood"])
        changes = {k: v for k, v in body.items() if k in ("show", "size", "walks")}
        if body.get("home") is True:
            changes["spot"] = None
        if changes:
            hika.save(changes)
            hika.helper.refresh()
        self._event(hika=hika.load())

    def _todos(self, body: dict) -> None:
        self._event(todos=desktop.change_todos(body))

    def _restart(self, body: dict) -> None:
        """The page asks when nothing is going on. Only new, readable code is a reason to."""
        ok = not radio.radio.playing() and not terminal.busy() and not boards.reading() and update.ready()
        self._event(ok=ok)
        if ok:
            threading.Timer(0.3, update.again.set).start()

    def _permission(self, body: dict) -> None:
        new = actions.set_permission(body.get("name"), body.get("level"))
        if new.get("devices") == "off":
            boards.close_board()            # turning the switch off lets go of any board at once
        self._event(permissions=new)

    def _event(self, **data) -> None:
        self.wfile.write(json.dumps(data).encode() + b"\n")
        self.wfile.flush()


def already_running(url: str) -> bool:
    """True when this app (not some other program) is on the port."""
    try:
        with urllib.request.urlopen(url + "/api/status", timeout=1) as r:
            return json.load(r).get("name") == APP_NAME
    except (OSError, ValueError, AttributeError):
        return False


def follow_system_theme(Gio, Gtk) -> None:
    """Pass the desktop's light or dark choice on to the page, live."""
    schema = "org.gnome.desktop.interface"
    known = Gio.SettingsSchemaSource.get_default().lookup(schema, True)
    if not known or not known.has_key("color-scheme"):
        return
    desktop = Gio.Settings.new(schema)

    def apply(*_):
        Gtk.Settings.get_default().set_property(
            "gtk-application-prefer-dark-theme",
            desktop.get_string("color-scheme") == "prefer-dark")
    desktop.connect("changed::color-scheme", apply)
    follow_system_theme.keep = desktop     # or it would be freed and stop working
    apply()


def open_window(url: str) -> bool:
    """Show the app in its own window until it is closed.

    Uses GTK and WebKit, which Ubuntu's desktop already has. Returns False
    when they are missing, so the caller can use the browser instead.
    """
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        gi.require_version("WebKit2", "4.1")
        from gi.repository import Gio, GLib, Gtk, WebKit2
    except (ImportError, ValueError):
        return False
    GLib.set_prgname(APP_NAME.lower())  # links the window to its menu entry
    if not Gtk.init_check(None)[0]:
        return False
    follow_system_theme(Gio, Gtk)
    # Some desktops ship an icon theme whose "missing icon" is an SVG, and on
    # machines where the sandboxed image loader can't start (no user namespaces)
    # loading it aborts GTK. Use the plain built-in icons for our own window so
    # the app always opens; this is this process only, not the user's setting.
    try:
        Gtk.Settings.get_default().set_property("gtk-icon-theme-name", "hicolor")
    except Exception:
        pass
    # Saved chats live here, separate from any browser.
    data = Path(GLib.get_user_data_dir()) / DATA_NAME
    manager = WebKit2.WebsiteDataManager(
        base_data_directory=str(data), base_cache_directory=str(data / "cache"))
    view = WebKit2.WebView.new_with_context(
        WebKit2.WebContext.new_with_website_data_manager(manager))
    window = Gtk.Window(title=APP_NAME)
    try:                       # the size it had before it updated itself
        size = [int(n) for n in os.environ.pop("HIKA_WINDOW", "").split(",")]
        window.set_default_size(max(400, size[0]), max(300, size[1]))
        if size[2]:
            window.maximize()
    except (ValueError, IndexError):
        window.set_default_size(1240, 780)
    window.set_icon_from_file(str(HERE / "icon.png"))
    window.add(view)
    window.connect("destroy", Gtk.main_quit)
    view.load_uri(url)
    window.show_all()
    hika.helper.wanted = True
    hika.helper.refresh()
    card.board.restore(os.environ.pop("HIKA_CARDS", ""))      # still on screen after an update
    view.grab_focus()

    def look_for_update():
        if update.again.is_set():
            os.environ["HIKA_WINDOW"] = "{},{},{}".format(*window.get_size(), int(window.is_maximized()))
            os.environ["HIKA_CARDS"] = card.board.kept()
            window.destroy()
            return False
        return True
    GLib.timeout_add(500, look_for_update)
    Gtk.main()
    terminal.stop()
    boards.close_board()
    radio.radio.stop()
    hika.helper.close()
    card.board.close()
    return True


def start_again(server) -> None:
    """Become the new version of the app, in place."""
    terminal.stop()
    boards.close_board()
    if server:
        server.shutdown()
        server.server_close()
    options = [a for a in sys.argv[1:] if a != "--browser"] + (["--no-open"] if "--browser" in sys.argv else [])
    os.execv(sys.executable, [sys.executable, str(HERE / "app.py"), *options])


def main() -> None:
    p = argparse.ArgumentParser(description=f"{APP_NAME}: chat with no API keys")
    p.add_argument("--port", type=int, default=PORT)
    p.add_argument("--browser", action="store_true",
                   help="use a browser tab instead of the app window")
    p.add_argument("--no-open", action="store_true", help="only run the server")
    args = p.parse_args()
    url = f"http://127.0.0.1:{args.port}"

    server = None
    if not already_running(url):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
        except OSError as e:
            raise SystemExit(f"Can't use port {args.port} ({e.strerror}). "
                             f"Try --port {args.port + 1}")
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
    if server:
        holdkey.key.start()
    if server and actions.reminders.load():       # set earlier, still to come
        threading.Thread(target=thread.wake, daemon=True).start()
    if server and desktop.load()["widgets"] and desktop.available() and not desktop.running():
        desktop.launch()
    print(f"{APP_NAME} is running at {url}", flush=True)

    try:
        if not args.no_open:
            if not args.browser and open_window(url):
                if update.again.is_set():
                    start_again(server)
                return  # window closed, so the app is done
            webbrowser.open(url)
        if server:
            print("Press Ctrl+C to stop.", flush=True)
            update.again.wait()
            start_again(server)
    except KeyboardInterrupt:
        terminal.stop()
        print("\nBye!")


if __name__ == "__main__":
    main()
