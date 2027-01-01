"""Things Hika can do on this computer.

Requests are understood here, by plain rules, and never by the AI model. That
keeps file names off the internet, and means text written by the model can
never start anything. Whatever is not recognised goes to the chat as usual.

Each kind of action has a permission: allow, ask or off. Files that can run as
programs always need a yes, whatever the permission says.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import secrets
import shutil
import subprocess
import time
import urllib.request
from collections import OrderedDict
from pathlib import Path
from urllib.parse import quote, quote_plus, urlencode

import alerts
import boards
import discord
import facts
import guide
import hands
import mail
import contacts
import notes
import digest
import files
import terminal
import machine
import git
import media
import pictures
import quick
import radio
import reminders
import stopwatch
import telegram
import thread
import watch
import windows

HOME = Path.home()
SETTINGS = HOME / ".local/share/jarvis/settings.json"
PERMISSIONS = {"apps": "allow", "sites": "allow", "files": "allow", "controls": "allow",
               "windows": "allow", "cursor": "allow", "posts": "ask",
               "watch": "allow", "shell": "ask"}
LEVELS = ("allow", "ask", "off")
ALWAYS_ASK = {"shell"}         # never simply allowed: each command needs its own yes
# These are simply on or off: each already waits for the person, or touches nothing.
SWITCHES = {"reminders": "Reminders and timers", "emails": "Writing email drafts",
            "lookup": "Looking things up online", "pictures": "Making pictures online", "mic": "Listening through the mic",
            "hands": "Hand control with the camera", "devices": "Connecting to boards over USB"}
# Switches that start OFF: the person turns them on deliberately, because they reach hardware.
SWITCHES_OFF = {"devices"}
LABELS = {"apps": "Opening apps", "sites": "Opening websites",
          "files": "Finding and opening files", "controls": "Volume, music and lock",
          "windows": "Arranging windows",
          "cursor": "Moving the cursor to show you things", "posts": "Posting to Discord or Telegram",
          "watch": "Using your watch", "shell": "Running terminal commands"}

SITES = {
    "youtube": "https://www.youtube.com", "instagram": "https://www.instagram.com",
    "whatsapp": "https://web.whatsapp.com", "gmail": "https://mail.google.com",
    "google": "https://www.google.com", "github": "https://github.com",
    "facebook": "https://www.facebook.com", "twitter": "https://x.com",
    "reddit": "https://www.reddit.com", "spotify": "https://open.spotify.com",
    "netflix": "https://www.netflix.com", "linkedin": "https://www.linkedin.com",
    "amazon": "https://www.amazon.com", "wikipedia": "https://www.wikipedia.org",
    "googlemaps": "https://maps.google.com", "maps": "https://maps.google.com",
    "telegram": "https://web.telegram.org", "chatgpt": "https://chatgpt.com",
}
SITE_ALIAS = {"yt": "youtube", "insta": "instagram", "ig": "instagram",
              "fb": "facebook", "wa": "whatsapp"}
FOLDERS = {"downloads": "DOWNLOAD", "documents": "DOCUMENTS", "desktop": "DESKTOP",
           "pictures": "PICTURES", "photos": "PICTURES", "music": "MUSIC",
           "videos": "VIDEOS"}
TYPES = {
    "pdf": "pdf", "document": "pdf doc docx odt txt md rtf", "doc": "doc docx odt",
    "photo": "jpg jpeg png webp heic gif", "picture": "jpg jpeg png webp heic gif",
    "image": "jpg jpeg png webp heic gif svg", "screenshot": "png jpg",
    "video": "mp4 mkv mov webm avi", "movie": "mp4 mkv mov webm avi",
    "song": "mp3 flac ogg m4a wav opus", "spreadsheet": "xlsx xls ods csv",
    "presentation": "pptx ppt odp", "zip": "zip tar gz 7z rar",
}
# Endings that mean "a file" even though some are also website endings.
FILE_ENDINGS = set(" ".join(TYPES.values()).split()) | set(
    "py js html css json sh zip md log ini yaml toml xml epub iso deb appimage".split())
RUNNABLE = {".sh", ".bash", ".run", ".desktop", ".appimage", ".py", ".pl", ".rb", ".js",
            ".jar", ".jnlp", ".exe", ".msi", ".bat", ".cmd", ".ps1", ".vbs", ".deb",
            ".rpm", ".flatpakref", ".snap"}
SKIP_DIRS = {"node_modules", "__pycache__", "venv", "env", "site-packages", "snap"}
SEARCH_SECONDS = 6


class ActionError(Exception):
    """A problem worth showing to the person, in plain words."""


# ---- permissions ----------------------------------------------------------

def permissions() -> dict:
    try:
        saved = json.loads(SETTINGS.read_text()).get("permissions", {})
    except (OSError, ValueError, AttributeError):
        saved = {}
    saved = saved if isinstance(saved, dict) else {}
    return ({k: saved[k] if saved.get(k) in LEVELS and not (k in ALWAYS_ASK and saved[k] == "allow") else default for k, default in PERMISSIONS.items()}
            | {k: ("allow" if saved.get(k) == "allow" else "off") if k in SWITCHES_OFF
               else ("off" if saved.get(k) == "off" else "allow") for k in SWITCHES})


def need(name: str) -> None:
    """Stops here when the person has switched this ability off."""
    if permissions().get(name) == "off":
        raise ActionError(f"{(LABELS | SWITCHES)[name]} is turned off in Settings.")


def set_permission(name, level) -> dict:
    if (name not in PERMISSIONS and name not in SWITCHES) or level not in LEVELS or (
            name in SWITCHES and level == "ask") or (name in ALWAYS_ASK and level == "allow"):
        raise ActionError("That permission does not exist.")
    new = permissions() | {name: level}
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps({"permissions": new}, indent=2))
    return new


# ---- offers: buttons the page can press, each tied to one prepared action --

_offers: OrderedDict[str, tuple] = OrderedDict()


def _offer(label: str, action: tuple, detail: str = "", folder: str = "") -> dict:
    key = secrets.token_urlsafe(12)
    _offers[key] = action
    while len(_offers) > 200:
        _offers.popitem(last=False)
    made = {"id": key, "label": label, "detail": detail}
    if folder:
        made["folder"] = _offer("Show in folder", ("path", folder, "files"))["id"]
    return made


def _ask(question: str, button: str, action: tuple) -> dict:
    return {"say": question, "confirm": True, "choices": [_offer(button, action)]}


def press(key) -> dict:
    """Do what a button was made for."""
    action = _offers.get(key) if isinstance(key, str) else None
    if not action:
        raise ActionError("That button has expired. Ask again.")
    if action[-1] == "yes":       # an approval counts once
        del _offers[key]
    return _do(action)


def _do(action: tuple) -> dict:
    """action = (kind, value, permission) plus "yes" once approved."""
    kind, value, area = action[:3]
    approved = action[-1] == "yes"
    if kind == "mail":
        return _send_mail(value, approved)
    if kind == "boardsend":
        return _board_send(*value, approved)
    if kind == "boardpick":
        return _board_pick(value)
    level = permissions()[area]
    if level == "off":
        return {"say": f"{LABELS[area]} is turned off in Settings."}
    if kind == "filewrite":
        path, content = value
        try:
            return {"say": files.write(path, content)}
        except files.FileError as e:
            return {"say": str(e)}
    if kind == "guide":
        return _guide(value, area, level, approved)
    if kind == "watch":
        return _use_watch(value, area, level, approved)
    if kind in ("radio", "windows", "discord", "telegram"):
        return _bigger(kind, value, area, level, approved)
    name = value[0] if kind == "app" else Path(value).name if kind == "path" else value
    if kind == "path":
        real = Path(value).resolve()
        if not real.exists():
            raise ActionError(f"{name} is no longer there.")
        runs = real.is_file() and (
            real.suffix.lower() in RUNNABLE or os.access(real, os.X_OK))
        if runs and not approved:
            return _ask(f"{name} can run as a program. Open it only if you trust it.",
                        "Open anyway", (*action[:3], "yes"))
    if level == "ask" and not approved:
        text = {"control": CONTROLS.get(value, ("",))[0], "video": f"Play {value} on YouTube"}.get(kind) or f"Open {name}"
        return _ask(f"{text}?", "Yes", (*action[:3], "yes"))
    if kind == "video":
        address, title = _first_video(value)
        _run(["xdg-open", address], "Your browser would not open.")
        _went("youtube")
        return {"say": f"Playing {title} on YouTube." if title else f"Here's what YouTube has for {value}."}
    if kind == "app":
        _run(["gio", "launch", value[1]], f"{name} would not start.")
        _went("spotify" if "spotify" in name.lower() else "")
    elif kind == "url":
        mail = value.startswith("mailto:")
        _run(["xdg-open", value], "No email app would open." if mail else "Your browser would not open.")
        if not mail:
            _went(value)
        name = "your email app" if mail else re.sub(r"^https?://(www\.)?|/.*$", "", value)
    elif kind == "path":
        _run(["gio", "open", value], f"No app could open {name}.")
        name = "your home folder" if real == HOME.resolve() else name
    elif kind == "control":
        return _control(value)
    return {"say": f"Opening {name}."}


def _guide(plan: dict, area: str, level: str, approved: bool) -> dict:
    if not approved and (level == "ask" or guide.careful(plan)):
        name = plan["steps"][-1][0]
        return _ask(f"Press {name}?" if plan["press"] else "Move the cursor to show you?", "Yes",
                    ("guide", plan, area, "yes"))
    return {"say": "Watch me. Ubuntu asks for your permission first, and Escape stops me.",
            "guide": guide.prepare(plan)}


def _bigger(kind: str, value, area: str, level: str, approved: bool) -> dict:
    """Music, side-by-side windows and Discord."""
    if kind == "discord":              # others will read it, so always a yes first
        if not approved:
            return _ask(f"Post this to your Discord channel?\n\n{value}", "Post it",
                        (kind, value, area, "yes"))
        try:
            discord.post(value)
        except discord.DiscordError as e:
            raise ActionError(str(e)) from e
        return {"say": "Posted to Discord."}
    if kind == "telegram":             # it reaches you on Telegram, so always a yes first
        if not approved:
            return _ask(f"Send this to yourself on Telegram?\n\n{value}", "Send it",
                        (kind, value, area, "yes"))
        try:
            telegram.send(value)
        except telegram.TelegramError as e:
            raise ActionError(str(e)) from e
        return {"say": "Sent on Telegram."}
    if level == "ask" and not approved:
        ask = f"Play {value}" if kind == "radio" else f"Put {value[0]} and {value[1]} side by side"
        return _ask(f"{ask}?", "Yes", (kind, value, area, "yes"))
    if kind == "windows":
        try:
            windows.side_by_side(*value)
        except hands.HandError as e:
            raise ActionError(str(e).replace("Hand control", "Moving windows")
                              .replace("so it stays off", "so I left them alone")) from e
        return {"say": f"{value[0]} should be on the left and {value[1]} on the right."}
    others = media.now_playing()
    if others.get("playing") and others.get("app") != "Hika":
        media.command("Pause")         # not two songs at once
    try:
        station = radio.radio.play(value)
    except radio.RadioError as e:
        raise ActionError(str(e)) from e
    return {"say": f"Playing {value} from {station}."}


def _use_watch(value: tuple, area: str, level: str, approved: bool) -> dict:
    """value = (what, detail). Takes a few seconds, more if the watch is asleep."""
    what, detail = value
    if level == "ask" and not approved:
        ask = {"send": f"Send this to your watch?\n\n{detail}", "buzz": "Buzz your watch?"}
        return _ask(ask.get(what, "Use your watch?"), "Yes", ("watch", value, area, "yes"))
    try:
        with watch.Watch() as w:
            if what == "buzz":
                w.find()
                return {"say": "I told your watch to buzz."}
            if what == "send":
                w.notify("Hika", detail)
                return {"say": "Sent. It's in your watch's message list."}
            if what == "face":
                w.set("face", detail)
                return {"say": f"Your watch is on face {detail} now."}
            facts = w.info()
    except (watch.WatchError, OSError) as e:
        raise ActionError(f"Your watch didn't answer: {e}.") from e
    if not isinstance(facts.get("battery" if what == "battery" else "steps"), int):
        raise ActionError("Your watch didn't share that. Try again.")
    if what == "battery":
        return {"say": f"Your watch is at {facts['battery']} percent."}
    return {"say": f"Your watch has counted {facts['steps']} steps today."}


def _run(command: list[str], problem: str) -> str:
    """Run a fixed command (never a shell) and report failure honestly."""
    try:
        done = subprocess.run(command, cwd=HOME, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=15, start_new_session=True, text=True)
    except subprocess.TimeoutExpired:
        return ""     # still starting, which is fine
    except OSError as e:
        raise ActionError(problem) from e
    if done.returncode:
        raise ActionError(problem)
    return done.stdout


# ---- volume, music, lock --------------------------------------------------

CONTROLS = {
    "louder": ("Turn the volume up",), "quieter": ("Turn the volume down",),
    "mute": ("Mute the sound",), "unmute": ("Turn the sound back on",),
    "PlayPause": ("Play or pause the music",), "Pause": ("Pause the music",),
    "Play": ("Play the music",), "Next": ("Skip to the next song",),
    "Previous": ("Go back a song",), "lock": ("Lock the screen",),
}


def _control(what: str) -> dict:
    sink, sorry = "@DEFAULT_AUDIO_SINK@", "The volume could not be changed."
    if what in ("mute", "unmute"):
        _run(["wpctl", "set-mute", sink, "1" if what == "mute" else "0"], sorry)
        return {"say": "Sound is off." if what == "mute" else "Sound is on."}
    if what in ("louder", "quieter") or what.isdigit():
        amount = f"{min(100, int(what))}%" if what.isdigit() else (
            "10%+" if what == "louder" else "10%-")
        _run(["wpctl", "set-volume", "-l", "1.0", sink, amount], sorry)
        now = re.search(r"[\d.]+", _run(["wpctl", "get-volume", sink], sorry))
        return {"say": f"Volume is {round(float(now[0]) * 100)} percent." if now else "Done."}
    if what == "lock":
        _run(["loginctl", "lock-session"], "The screen could not be locked.")
        return {"say": "Locked."}
    if not media.command(what):
        if what == "Play":
            return _do(("radio", "pop", "controls", "yes"))
        return {"say": "Nothing is playing right now."}
    return {"say": {"Next": "Next song.", "Previous": "Previous song.", "Pause": "Paused.",
                    "Play": "Playing."}.get(what, "Done.")}


# ---- finding things -------------------------------------------------------

def _plain(text: str) -> str:
    return re.sub(r"[\W_]", "", text.lower())


def apps() -> list[tuple[str, str, str]]:
    """(name, .desktop file, program) for each app in the menu."""
    try:
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio
    except (ImportError, ValueError):
        return []
    found = {}
    first = [Gio.AppInfo.get_default_for_type("x-scheme-handler/https", False)]
    for app in first + Gio.AppInfo.get_all():
        if app and app.should_show() and app.get_filename():
            name = app.get_display_name()
            found.setdefault(_plain(name), (
                name, app.get_filename(), Path(app.get_executable() or "").name))
    return list(found.values())


def _match_app(wanted: str) -> tuple[list[tuple], bool]:
    """(matching apps, whether the match is certain)."""
    everything, goal = apps(), _plain(wanted)
    if goal in ("browser", "webbrowser", "mybrowser") and everything:
        return everything[:1], True      # the default browser is listed first
    goal = {"vscode": "code", "filemanager": "files", "calc": "calculator"}.get(goal, goal)
    shared = {"python3", "flatpak", "env", "sh", "bash", "snap"}
    exact = [a for a in everything if goal == _plain(a[0])] or [
        a for a in everything if goal == _plain(a[2]) and a[2] not in shared]
    if exact:
        return exact[:1], True
    words = re.findall(r"\w+", wanted.lower())
    part = [a for a in everything
            if words and all(w in re.findall(r"\w+", a[0].lower()) for w in words)]
    if part:
        return part[:5], len(part) == 1
    close = difflib.get_close_matches(goal, [_plain(a[0]) for a in everything], 1, 0.8)
    return [a for a in everything if close and _plain(a[0]) == close[0]], False


def _folder(word: str) -> Path | None:
    word = _plain(re.sub(r"\bfolder\b", "", word.lower()))
    if word in ("home", "myfiles"):
        return HOME
    if word not in FOLDERS:
        return None
    path = HOME / FOLDERS[word].title()
    if shutil.which("xdg-user-dir"):
        path = Path(_run(["xdg-user-dir", FOLDERS[word]], "").strip() or path)
    return path if path.is_dir() else None


def search(words: list[str], endings: set[str], where: Path) -> tuple[list[Path], bool]:
    """Newest matches first, and whether the search ran out of time."""
    hits, deadline = [], time.monotonic() + SEARCH_SECONDS
    for folder, dirs, files in os.walk(where):
        if time.monotonic() > deadline:
            break
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in SKIP_DIRS]
        for name in files + ([] if endings else dirs):
            low = name.lower()
            if low.startswith(".") or (endings and low.rpartition(".")[2] not in endings):
                continue
            if all(w in low or w in _plain(low) for w in words):
                path = Path(folder, name)
                try:
                    hits.append((path.stat().st_mtime, path))
                except OSError:
                    pass
    else:
        deadline = float("inf")
    hits.sort(key=lambda h: h[0], reverse=True)
    return [p for _, p in hits], deadline != float("inf")


def _show_results(words, endings, where, asked) -> dict:
    hits, cut_short = search(words, endings, where)
    if not hits:
        return {"say": f"I couldn't find {asked}." + (
            " The search ran out of time, so it may still be there." if cut_short else "")}
    count = f"{len(hits)} matches" if len(hits) > 1 else "one match"
    more = " Here are the newest." if len(hits) > 6 else ""
    return {"say": f"I found {count}.{more}", "choices": [
        _offer(p.name, ("path", str(p), "files"),
               str(p.parent).replace(str(HOME), "Home", 1), str(p.parent))
        for p in hits[:6]]}


# ---- understanding requests -----------------------------------------------

POLITE = re.compile(
    r"^(?:(?:hey|hi|ok|okay)[ ,]+)?(?:jarvis[ ,]+)?(?:(?:can|could|would|will) you[ ,]+)?"
    r"(?:please[ ,]+)?(?:i want (?:you )?to[ ]+)?", re.I)
FILLER = set("a an the my me all any some of for in on from with named called about file files "
             "folder folders latest newest recent last new computer laptop pc disk this that "
             "is are where please".split())


def understand(text: str, place: dict | None = None) -> dict | None:
    """Carry out a request, or return None when it is ordinary chat. place: the person's own city."""
    if typed := _typed_git(text.strip()):            # before any tidying: the dot in "git add ." matters
        return _git(typed) or _typed(typed)
    text = POLITE.sub("", text.strip(), count=1).strip(" .!?")
    for _ in range(4):   # peel off trailing "fast", "quickly", "now", "please"...
        shorter = re.sub(r"[ ,]+(?:please|for me|right now|now|fast(?:er)?|quick(?:ly)?|real quick|asap|immediately|pronto|pls|plz)$", "", text, flags=re.I).strip()
        if shorter == text:
            break
        text = shorter
    if not text or len(text) > 200 or "\n" in text:
        return None
    text = _from_hindi(text)
    if board := _board_command(text):       # a recognised board takes plain requests first
        return board
    if words := pictures.wanted(text):
        need("pictures")
        style, shape = pictures.hint(text)
        return {"draw": words, "style": style, "shape": shape}
    if known := facts.answer(text, place, permissions().get("lookup") != "off"):
        return known
    return _site_first(text) or _both(text) or _one(text)


def _one(text: str) -> dict | None:
    if known := quick.answer(text):
        return {"say": known}
    if plan := guide.lesson(text):
        return _do(("guide", plan, "cursor"))
    return (_watch(text) or _stopwatch(text) or _remind(text) or _controls(text) or _discord(text) or _telegram(text) or _contact(text) or _note(text) or _git(text) or _terminal(text) or _board(text) or _machine(text) or _file(text) or _summarize(text) or _email(text) or _side_by_side(text)
            or _web_search(text) or _here(text) or _music(text) or _open(text) or _find(text) or _video(text))


def _stopwatch(text: str) -> dict | None:
    """A plain count-up stopwatch, kept locally. Separate from timers and alarms."""
    if re.fullmatch(r"(?:start|begin|run)(?: a| the| my)? stop ?watch|start timing", text, re.I):
        stopwatch.start()
        return {"say": "Stopwatch started. Say \u201cstop the stopwatch\u201d when you're done."}
    if re.fullmatch(r"(?:stop|end|finish)(?: the| my)? stop ?watch", text, re.I):
        if not stopwatch.running():
            return {"say": "The stopwatch isn't running."}
        return {"say": f"Stopped \u2014 that was {stopwatch.phrase(stopwatch.stop())}."}
    if re.fullmatch(r"(?:reset|restart)(?: the| my)? stop ?watch", text, re.I):
        stopwatch.start()
        return {"say": "Stopwatch reset to zero."}
    if re.fullmatch(r"(?:how long has it been|check(?: the| my)? stop ?watch"
                    r"|what(?:'s| is) (?:on )?(?:the )?stop ?watch|stop ?watch|time on the stop ?watch)\??", text, re.I):
        if not stopwatch.running():
            return {"say": "The stopwatch isn't running. Say \u201cstart a stopwatch\u201d to begin."}
        return {"say": f"{stopwatch.phrase(stopwatch.elapsed())} so far."}
    return None


def _watch(text: str) -> dict | None:
    my = r"(?:my |the )?(?:smart ?)?watch"
    if re.fullmatch(rf"(?:buzz|vibrate|ring|find|ping) {my}|where(?: is|'s|’s) {my}|make {my} (?:buzz|vibrate)", text, re.I):
        return _do(("watch", ("buzz", ""), "watch"))
    if re.fullmatch(rf"(?:what(?: is|'s|’s) |check |show )?{my}(?:'s|’s)? (?:battery|charge)(?: level)?"
                    rf"|how much (?:battery|charge) (?:does {my} have|is left (?:on|in) {my})", text, re.I):
        return _do(("watch", ("battery", ""), "watch"))
    if re.fullmatch(rf"(?:what are |check |show )?{my}(?:'s|’s)? steps|how many steps (?:does {my} (?:say|show|have)"
                    r"|have i (?:walked|done|taken)(?: today)?)|(?:show )?my steps(?: today)?", text, re.I):
        return _do(("watch", ("steps", ""), "watch"))
    if m := re.fullmatch(rf"(?:change|set|switch|put) {my}(?:'s|’s)? face to (?:number )?(\d{{1,2}})", text, re.I):
        low, high = watch.Watch.SETTINGS["face"][2:]
        if not low <= int(m[1]) <= high:
            return {"say": f"Pick a face from {low} to {high}."}
        return _do(("watch", ("face", int(m[1])), "watch"))
    m = (re.fullmatch(rf"(?:turn|switch) (on|off) (?:the |my )?(all |discord |e?mail |calendar )?(?:alerts|notifications) (?:on|to|for) {my}", text, re.I)
         or re.fullmatch(rf"(?:turn|switch) (?:the |my )?(?P<kind>all |discord |e?mail |calendar )?(?:alerts|notifications) (?:on|to|for) {my} (?P<on>on|off)", text, re.I))
    if m:
        on, kind = (m["on"], m["kind"]) if "on" in m.groupdict() else (m[1], m[2])
        kind = {"mail": "email"}.get((kind or "all").strip().lower(), (kind or "all").strip().lower())
        now = [alerts.KINDS[k] for k, yes in alerts.choose(kind, on.lower() == "on").items() if yes]
        return {"say": f"Alerts that go to your watch: {', '.join(now) or 'none'}."}
    m = (re.fullmatch(rf"(?:send|say|write|put|show) (.+?) (?:to|on) {my}", text, re.I)
         or re.fullmatch(rf"(?:tell|message|text) {my}(?: that| saying)?[ :,]+(.+)", text, re.I))
    if not m or m[1].lower() in ("a message", "this", "that", "something", "it"):
        return None
    return _do(("watch", ("send", m[1].strip(" \"'“”")), "watch"))


def _discord(text: str) -> dict | None:
    m = (re.fullmatch(r"(?:post|say|send|announce|write|put)(?: a message| this)? (?:on|to|in) (?:my |the )?discord"
                      r"(?: channel| server)?(?: saying| that)?[ :,]+(.+)", text, re.I)
         or re.fullmatch(r"tell (?:my |the )?discord(?: channel| server)?(?: that)?[ :,]+(.+)", text, re.I)
         or re.fullmatch(r"(?:post|say|send|announce|write|put) (.+?) (?:on|to|in) (?:my |the )?discord"
                         r"(?: channel| server)?", text, re.I))
    if not m or m[1].lower() in ("a message", "this", "that", "something", "it"):
        return None
    words = m[1].strip(" \"'“”")
    if permissions()["posts"] != "off" and not discord.load():
        return {"say": "Add your Discord channel's link in Settings first, then ask me again."}
    return _do(("discord", words[:1].upper() + words[1:], "posts"))

def _telegram(text: str) -> dict | None:
    m = (re.fullmatch(r"(?:send|message|text|ping|post|say|write)(?: me)?(?: a message| this| a note)?"
                      r" (?:on|to|via|through|in) (?:my )?telegram(?: chat)?(?: saying| that)?[ :,]+(.+)", text, re.I)
         or re.fullmatch(r"tell (?:my )?telegram(?: that)?[ :,]+(.+)", text, re.I)
         or re.fullmatch(r"(?:send|message|text|ping|post|say|write)(?: me)? (.+?) (?:on|to|via|through|in)"
                         r" (?:my )?telegram(?: chat)?", text, re.I))
    if not m or m[1].lower() in ("a message", "this", "that", "something", "it", "a note"):
        return None
    words = m[1].strip(" \"'\u201c\u201d")
    if not words:
        return None
    if permissions()["posts"] != "off" and not telegram.ready():
        return {"say": "Set up Telegram in Settings first, then ask me again."}
    return _do(("telegram", words[:1].upper() + words[1:], "posts"))


def _send_mail(value: tuple, approved: bool) -> dict:
    """Send a drafted email from the person's own address, once they press Send."""
    to, subject, body = value
    need("emails")
    if not mail.ready():
        return {"say": "Set up your email in Settings first, then I can send it for you."}
    if not approved:
        return _ask(f"Send this email to {to}?", "Send it", ("mail", value, "emails", "yes"))
    try:
        mail.send(to, subject, body)
    except mail.MailError as e:
        raise ActionError(str(e)) from e
    return {"say": "Sent."}


def email_offer(to: str, subject: str, body: str) -> dict:
    """A draft to look at. Hika sends it when the account is set up and the person presses Send."""
    body = body.strip()[:1500]
    mailto = f"mailto:{quote(to, safe='@')}?" + urlencode({"subject": subject, "body": body}, quote_via=quote)
    gmail = "https://mail.google.com/mail/?" + urlencode(
        {"view": "cm", "fs": 1, "to": to, "su": subject, "body": body}, quote_via=quote)
    head = (f"To: {to}\n" if to else "") + (f"Subject: {subject}\n" if subject else "")
    can_send = bool(to) and mail.ready()
    choices = []
    if can_send:
        choices.append(_offer("Send it", ("mail", (to, subject, body), "emails", "yes")))
    choices += [_offer("Open in Gmail", ("url", gmail, "sites")),
                _offer("Open in email app", ("url", mailto, "sites"))]
    note = ("I'll send it from your address when you press Send." if can_send
            else "It isn't sent until you send it yourself.")
    return {"say": f"Here's the draft. {note}\n\n{head}\n{body}".rstrip(), "choices": choices}


def _note(text: str) -> dict | None:
    """Remember, recall or forget little notes \u2014 no setup, all kept locally."""
    explicit = re.fullmatch(r"(?:what did i (?:say|tell you|note|write)|what (?:are|were) my notes?"
                            r"|(?:show|list|read)(?: me)? my notes?)(?:\s+(?:about|on|regarding|of))?\s*(?P<q>.*?)\??", text, re.I)
    soft = re.fullmatch(r"(?:what do you remember|do you remember)(?:\s+(?:about|of))?\s*(?P<q>.*?)\??", text, re.I)
    ask = explicit or soft
    if ask:
        q = ask["q"].strip(" ?.")
        hits = notes.recall(q)
        if hits:
            shown = hits[:6]
            body = "; ".join(n["text"] for n in shown)
            more = f" (and {len(hits) - len(shown)} more)" if len(hits) > len(shown) else ""
            head = "Here's what I've got" + (f" about {q}" if q else "") + ": "
            return {"say": head + body + more + "."}
        if explicit:
            if not notes.everyone():
                return {"say": "I haven't got any notes saved yet. Say \u201cremember that \u2026\u201d and I'll keep it."}
            return {"say": (f"I don't have a note about {q}." if q else "I haven't got any notes yet.")}
        return None                                   # soft + nothing saved: let the AI answer
    drop = re.fullmatch(r"forget (?:the |my |that |everything |what i (?:said|told you) )?"
                        r"(?:notes? )?(?:about |on |that )?(?P<q>.+)", text, re.I)
    if drop and not contacts.ADDRESS.search(text) and notes.recall(drop["q"].strip(" ?.")):
        notes.forget(drop["q"].strip(" ?."))
        return {"say": "Done \u2014 I've forgotten that."}
    save = re.fullmatch(r"(?:please\s+)?(?:remember|note|jot)(?: that| this| down)?[:]?\s+(?P<x>.+)"
                        r"|(?:make a note|keep in mind|just so you know|note to self|for the record)"
                        r"(?: that| of|:)?\s+(?P<y>.+)", text, re.I)
    if not save:
        return None
    body = (save["x"] or save["y"]).strip()
    if re.match(r"to\s+\w", body, re.I):              # "remember to call" is a reminder, not a note
        return None
    try:
        notes.remember(body)
    except notes.NoteError as e:
        return {"say": str(e)}
    return {"say": "Got it \u2014 I'll remember that."}


def _summarize(text: str) -> dict | None:
    """Summarize a web page or a local file. The AI writes the summary; the
    page/file is only read here \u2014 Hika never makes up what's in it."""
    m = re.fullmatch(r"(?:please\s+)?(?:summar(?:ise|ize)|sum up|tl;?dr|digest|recap"
                     r"|give me (?:a |the )?(?:summary|gist|rundown|tldr)(?: of)?"
                     r"|what(?:'s| is| does it) (?:in|say in)?)\s+(?:the\s+|this\s+|that\s+|my\s+)?(?P<t>.+)",
                     text, re.I)
    if not m:
        return None
    target = m["t"].strip().strip("\"'\u201c\u201d\u2018\u2019 ")
    target = re.sub(r"\s+(?:for me|please|quickly|briefly)$", "", target, flags=re.I).strip()
    if not target:
        return None
    link = re.match(r"(?:https?://|www\.)\S+|[\w.-]+\.(?:com|org|net|io|gov|edu|co|dev|ai|uk|in)\b\S*", target, re.I)
    if link:
        url = link.group(0).rstrip(".,)")
        return {"say": f"Reading {url}\u2026", "digest": {"source": url, "kind": "url", "label": url}}
    if re.search(r"[\\/]", target) or target.startswith("~") or re.search(r"\.\w{1,5}$", target):
        label = re.split(r"[\\/]", target)[-1] or target
        return {"say": f"Reading {label}\u2026", "digest": {"source": target, "kind": "file", "label": label}}
    return None                       # "summarize the meeting" with no file/page: let the AI handle it


_PATH = r"(?P<p>~?[\w./-]+\.\w{1,6})"          # a file path ending in an extension


def _file(text: str) -> dict | None:
    """Read a text file into the chat, or save the last reply to one (with a yes first).
    The content for a save is the previous reply, which the app supplies — never invented."""
    text = text.strip()
    m = re.fullmatch(rf"(?:please\s+)?save\s+(?:that|this|it|your (?:reply|answer|code)|the code)\s+"
                     rf"(?:as|to|into?)\s+(?:the\s+|my\s+|a\s+)?(?:file\s+)?{_PATH}", text, re.I)
    if m:
        return {"file": {"op": "write", "path": m["p"], "from": "prior"}}
    m = re.fullmatch(rf"(?:please\s+)?(?:read|show me|show|display|cat|what'?s in)\s+"
                     rf"(?:the\s+|my\s+)?(?:file\s+)?{_PATH}(?:\s+here)?", text, re.I)
    if m:
        return {"file": {"op": "read", "path": m["p"]}}
    return None


def offer_write(path: str, content: str) -> dict:
    """Ask before saving a file. Raises files.FileError if the path or content is no good."""
    if permissions()["files"] == "off":
        return {"say": f"{LABELS['files']} is turned off in Settings."}
    info = files.plan(path, content)
    n = info["lines"]
    question = (f"Replace {info['label']} ({n} line{'' if n == 1 else 's'})? This overwrites what's there."
                if info["exists"] else f"Save {n} line{'' if n == 1 else 's'} to {info['label']}?")
    action = ("filewrite", (info["path"], content), "files", "yes")
    return {"say": question, "confirm": True, "choices": [_offer("Save", action)]}


def _terminal(text: str) -> dict | None:
    """A request to run a command the person named. Backticks, or the word terminal/shell,
    is required, so 'run firefox' still opens the app and only a clear command comes here.
    The command is never invented — it comes straight from what the person typed."""
    text = text.strip()
    for pattern in (
            r"(?:please\s+)?run\s+`(?P<c>[^`]+)`",
            r"(?:please\s+)?run\s+(?:the\s+)?command\s+(?P<c>.+)",
            r"(?:please\s+)?run\s+(?P<c>.+?)\s+in\s+(?:the\s+|a\s+)?(?:terminal|shell|command\s*line)",
            r"(?:in\s+(?:the\s+)?)?(?:terminal|shell|command\s*line)\s*[:,]\s*(?P<c>.+)"):
        m = re.fullmatch(pattern, text, re.I)
        if m and (command := m["c"].strip()):
            return {"shell": {"command": command}}
    return None


def _git(text: str) -> dict | None:
    """A git request. A look is one of git.py's own fixed commands; everything else is marked
    to ask first. What the person typed is kept exactly, never invented by the AI. "plain"
    marks words that mean git only when the terminal is in a repo."""
    text = text.strip()
    low = re.sub(r"\s+", " ", text).rstrip(" ?.!").lower()

    def look(command):
        return {"git": {"command": command, "read": True, "plain": not re.search(r"\b(?:git|commits?|branch(?:es)?)\b", low)}}

    def write(command):
        return {"git": {"command": command, "read": False, "plain": not re.search(r"\b(?:git|commit|branch)\b", low)}}

    # --- looking at the repo ---
    if re.fullmatch(r"(?:git )?status|what(?:'s| has| is)? changed|any (?:uncommitted )?changes|anything changed", low):
        return look(git.LOOKS["status"])
    if re.fullmatch(r"git diff --staged|staged (?:changes|diff)|what'?s staged", low):
        return look(git.LOOKS["staged"])
    if re.fullmatch(r"(?:git )?diff|show (?:me )?(?:the )?(?:git )?diff|what did i change|show (?:me )?(?:my )?changes", low):
        return look(git.LOOKS["diff"])
    if m := re.fullmatch(r"(?:show (?:me )?(?:the )?)?(?:last|recent) ([1-9]\d{0,3}) commits", low):
        return look(f"git log --oneline -{m[1]}")
    if re.fullmatch(r"git log|show (?:me )?(?:the )?(?:git |commit )(?:log|history)|commit history|(?:recent|last) commits", low):
        return look(git.LOOKS["log"])
    if re.fullmatch(r"(?:what|which) branch(?: am i on)?|current branch|git branch --show-current", low):
        return look(git.LOOKS["branch"])
    if re.fullmatch(r"git branch(?: -a| --all)?|(?:list |show )?branches|what branches(?: are there)?", low):
        return look(git.LOOKS["branches"])
    if re.fullmatch(r"git remotes?|(?:list |show )(?:git )?remotes?", low):
        return look(git.LOOKS["remotes"])

    # --- changing the repo: always asks first ---
    said = r"(?:with (?:the )?message |saying )"
    if m := (re.fullmatch(rf"(?:git )?commit (?:{said}|-m )?([\"'])(?P<m>.+)\1[.!]?", text, re.I | re.S)
             or re.fullmatch(rf"(?:git )?commit {said}(?P<m>.+)", text, re.I | re.S)):
        return write(git.commit(m["m"].strip()))
    if low in ("commit", "git commit", "commit my changes", "commit changes"):
        return {"say": 'What should the commit message be? For example: commit "fix the login bug"'}
    if re.fullmatch(r"(?:git add|stage|add)(?: -a| all| everything| my changes| all changes)", low):
        return write("git add -A && git status --short")       # shows what is now in
    if re.fullmatch(r"(?:git )?push(?: changes| it)?", low):
        return write("git push")
    if re.fullmatch(r"(?:git )?pull(?: changes)?", low):
        return write("git pull")
    if re.fullmatch(r"(?:git )?fetch", low):
        return write("git fetch")
    if re.fullmatch(r"(?:git )?stash(?: (?:my )?changes)?", low):
        return write("git stash")
    name = r"(?P<b>\w[\w./+-]*?)[?.!]?"                        # never starts with "-", which git would obey
    if m := re.fullmatch(rf"(?:create|make|new)(?: a)?(?: new)? branch (?:called |named )?{name}", text, re.I):
        return write(f"git switch -c {m['b']}")
    if m := re.fullmatch(rf"(?:checkout|(?:switch|change) to)(?: the)? branch {name}", text, re.I):
        return write(f"git switch {m['b']}")                   # unlike checkout, can't overwrite a file

    return None


def _typed_git(text: str) -> str:
    """The text when it is a git command typed out, else "". A question about git is chat."""
    command = (r"git (?:-\S.*|(?:add|am|apply|archive|bisect|blame|branch|cat-file|checkout|cherry-pick|clean|clone|commit|config"
               r"|describe|diff|fetch|format-patch|gc|grep|init|log|ls-files|merge|mv|pull|push|rebase|reflog|remotes?|reset|restore"
               r"|rev-parse|revert|rm|shortlog|show|stash|status|submodule|switch|tag|worktree)(?:[\s;&|].*)?)")
    return text if len(text) <= 1000 and not text.endswith("?") and "\n" not in text and re.fullmatch(command, text) else ""


def _typed(command: str) -> dict:
    """Any other git command the person typed, exactly as typed: always asks."""
    return {"git": {"command": command, "read": False, "plain": False}}


def _machine(text: str) -> dict | None:
    """A question about what this computer is — its system, processor, memory, graphics
    or disks. The answer is read from the machine itself, never the AI."""
    t = re.sub(r"\s+", " ", text.strip().lower()).rstrip("?.! ")
    thing = r"(?:this |my )?(?:computer|machine|pc|laptop|system)"
    patterns = (
        rf"(?:system|machine|hardware|computer) (?:info|information|report|specs?|details)",
        rf"(?:what are |show (?:me )?)?(?:my|{thing}'?s?) (?:specs?|hardware|details)",
        rf"what(?:'s| is| does)?(?: there)? (?:in|inside|on|about) {thing}(?: have)?",
        rf"what does {thing} (?:have|run)",
        rf"tell me about {thing}",
    )
    if any(re.fullmatch(p, t) for p in patterns):
        return {"say": machine.report()}
    return None


_BOARD = r"(?:(?:the |my )?(?:arduino|uno|r4|microcontroller|(?:arduino |usb )board|serial port))"


def _board(text: str) -> dict | None:
    """Boards on a USB cable: see what's plugged in, connect and read it live, send it one
    line, or disconnect. The line sent is what the person typed, never the AI's words or the
    board's own output. Plain "board" and "device" mean other things too (a board of
    directors, a Bluetooth device), so they count only when a board is really there."""
    t = re.sub(r"\s+", " ", text.strip()).rstrip(" ?.!").lower()
    linked = boards.board() is not None
    it = rf"(?:{_BOARD}|(?:the |my )?board)"

    # --- see what's connected (read-only; works even with the switch off, to help set up) ---
    sure = re.fullmatch(rf"(?:is|are) {_BOARD} (?:connected|plugged in|there)|(?:can|do) you see {_BOARD}|(?:find|detect) {_BOARD}"
                        r"|(?:scan for|find|detect|list|show)(?: me)?(?: the| my| any)? (?:serial ports|arduinos|usb boards)"
                        r"|what(?:'s| is)? (?:on|connected to|plugged into) (?:the )?(?:usb|serial)(?: ports?)?", t)
    maybe = re.fullmatch(rf"what(?:'s| is) (?:connected|plugged in)|(?:is|are) {it} (?:connected|plugged in|there)|(?:can|do) you see {it}"
                         r"|(?:scan for|find|detect|list|show)(?: me)?(?: the| my| any)? (?:usb )?(?:ports?|devices?|boards?)", t)
    if sure or maybe:
        ports = boards.scan()
        if not ports and not sure:
            return None
        say = boards.describe(ports)
        if ports and permissions().get("devices") == "off":
            say += " Turn on \u201cConnecting to boards over USB\u201d in Settings and I can read it."
        return {"say": say}

    # --- disconnect / stop reading (always allowed, so you can stop any time) ---
    if re.fullmatch(rf"(?:disconnect|unplug)(?: from)? {_BOARD}|(?:stop (?:reading|monitoring|listening to)|close) {_BOARD}|close (?:the )?serial monitor", t) or (
            linked and re.fullmatch(rf"disconnect|(?:disconnect|unplug)(?: from)? {it}|(?:stop (?:reading|monitoring|listening to)|close) {it}"
                                    r"|stop (?:reading|monitoring|listening)", t)):
        return _board_close()

    # --- send one line to the board ---
    to = it if linked else _BOARD
    m = (re.fullmatch(rf"(?:send|write|transmit) (?P<x>.+) to {to}", text, re.I)
         or re.fullmatch(rf"(?:tell|message) {to}(?: to |[ :,]+)(?P<x>.+)", text, re.I))
    if m:
        line = re.sub(r"^([\"'])(.+)\1$|^\u201c(.+)\u201d$", lambda q: q[2] or q[3], m["x"].strip())
        if not re.match(r"(?:(?:an?|the|my|this|that) )?(?:e-?mails?|letter|message|file|report|note|picture|photo|it|this|that|something)\b", line, re.I):
            return board_line(line)

    # --- connect and read it live ---
    speed = r"(?: at (?P<baud>\d{2,7})(?: baud)?)?"
    if m := (re.fullmatch(rf"(?:connect(?: to)?|open|read(?: from)?|monitor|listen to|talk to) {_BOARD}{speed}", t)
             or re.fullmatch(rf"(?:connect(?: to)?|read from|monitor) {it}{speed}", t)
             or re.fullmatch(rf"(?:open|show)(?: me)? (?:the )?serial monitor{speed}", t)
             or re.fullmatch(rf"what(?:'s| is) {_BOARD} (?:sending|saying|printing){speed}", t)):
        need("devices")
        baud = int(m["baud"]) if m["baud"] else None     # None: worked out from what it sends
        if baud and baud not in boards.BAUDS:
            return {"say": f"I can't use {baud}. These speeds work: {', '.join(map(str, boards.BAUDS))}."}
        return _board_open(baud)
    return None


def _board_open(baud: int | None) -> dict:
    """Pick a board and hand the page a one-time token to open and read it. Opens nothing
    here \u2014 the port is opened, streaming, on /api/board. Connects by itself only to a single
    real Arduino. The chips in clones are also in printers and phones, so those are asked."""
    ports = boards.scan()
    if not ports:
        return {"say": boards.describe(ports)}           # the "plug one in" message
    if busy := _board_busy():
        return busy
    arduinos = [p for p in ports if p["vid"] in ("2341", "2a03")]
    if len(arduinos) == 1:
        return _board_pick((arduinos[0]["path"], baud, arduinos[0]["name"]))
    return {"say": "Which one should I connect to?" if len(ports) > 1 else
                   f"I can see {boards.describe(ports)[10:-1]}. I can't tell if it's an Arduino. Is this your board?",
            "choices": [_offer(f"{p['name']}, {Path(p['path']).name}", ("boardpick", (p["path"], baud, p["name"]), "devices"))
                        for p in ports]}


def _board_busy() -> dict | None:
    if boards.owner() == "hika-body":
        return {"say": "A board is already connected as Hika's body. Disconnect it from the body controls first."}
    if boards.reading():
        return {"say": "I'm already reading a board. Say \u201cdisconnect\u201d first, then connect again."}
    return None


def _board_pick(value: tuple) -> dict:
    """Stage one chosen board and tell the page to open its live monitor."""
    path, baud, name = value
    need("devices")
    if busy := _board_busy():
        return busy
    try:
        token = boards.stage(path, baud, name)
    except boards.BoardError as e:
        return {"say": str(e)}
    return {"say": f"Connecting to {name} on {path}\u2026 I'll show what it sends. Say "
                   "\u201csend \u2026 to the board\u201d to talk to it, or \u201cdisconnect\u201d to stop.",
            "quiet": True,
            "board": {"op": "monitor", "path": path, "name": name, "baud": baud, "token": token}}


def board_line(line: str) -> dict:
    """Send one line the person typed, asking the first time on each connection."""
    need("devices")
    link = boards.board()
    if link is None:
        return {"say": "No board is connected. Say \u201cconnect to the arduino\u201d first, then I can send it a line."}
    if boards.owner():
        return {"say": "That board is running as Hika's body, so I can't send it lines from here."}
    return _board_send(line, link.key)


def _board_send(line: str, key: str, approved: bool = False) -> dict:
    """key: the connection the person was asked about. A yes never reaches another board."""
    need("devices")
    link = boards.board()
    if link is None or link.key != key:
        return {"say": "That board isn't connected any more, so I sent nothing. Connect it and ask again."}
    if not approved and not link.sent:
        return _ask(f"Send \u201c{line}\u201d to the board on {link.path}? It may move something wired to it.",
                    "Send it", ("boardsend", (line, key), "devices", "yes"))
    try:
        link.send(line)
    except boards.BoardError as e:
        return {"say": str(e)}
    except OSError:
        return {"say": "I couldn't send that \u2014 the board may have been unplugged."}
    link.sent = True
    return {"say": f"Sent \u201c{line}\u201d to the board.", "sent": True}


def _board_close() -> dict:
    if boards.board() is None:
        return {"say": "No board is connected."}
    if boards.owner() == "hika-body":
        return {"say": "That board is running as Hika's body \u2014 turn it off from the body controls, not here."}
    boards.close_board()
    return {"say": "Disconnected from the board."}


# --- plain requests for the recognised Hika sketch, only while such a board is connected ---

COLORS = {"red": (255, 0, 0), "green": (0, 255, 0), "blue": (0, 0, 255), "white": (255, 255, 255),
          "yellow": (255, 255, 0), "cyan": (0, 255, 255), "aqua": (0, 255, 255), "magenta": (255, 0, 255),
          "pink": (255, 60, 120), "orange": (255, 90, 0), "purple": (150, 0, 255), "violet": (150, 0, 255),
          "on": (255, 255, 255), "off": (0, 0, 0), "black": (0, 0, 0), "nothing": (0, 0, 0)}


def _board_command(text: str) -> dict | None:
    """Plain requests that only make sense with the Hika sketch on a connected board, such as
    'make the light blue' or 'what's the distance'. Returns None \u2014 so the words go where they
    normally would \u2014 unless a board running that sketch is actually connected."""
    link = boards.board()
    if link is None or not getattr(link, "firmware", False):
        return None
    if said := _firmware_command(text, link):
        return said
    # Two at once: the AI must not answer this, since it could claim to have moved something.
    parts = re.split(r",? (?:and then|and|then) ", text, flags=re.I)
    if len(parts) > 1 and all(re.match(_BOARD_WORDS, p, re.I) for p in parts):
        return {"say": "One thing at a time for the board, please. Ask me for the first one, then the next."}
    return None


_BOARD_WORDS = r"(?:(?:set|make|turn|change|move|rotate|put)(?: on| off)?(?: the)? (?:rgb|led|light|lamp|servo)|servo|beep|buzz|led|rgb)\b"


def _firmware_command(text: str, link) -> dict | None:
    t = re.sub(r"\s+", " ", text.strip()).rstrip(" ?.!").lower()

    # --- reading the sensors (no send) ---
    if re.fullmatch(r"(?:what(?:'s| is)(?: the)?|read(?: me)?(?: the)?) distance(?: reading| sensor)?"
                    r"|how far(?: away)? (?:is (?:it|the nearest thing))", t):
        return _reading(link, "dist", "a distance reading", "The nearest thing is {} cm away.",
                        gone=(-1, "Nothing is in range right now."))
    if re.fullmatch(r"(?:what(?:'s| is)(?: the)?) light(?: level| reading| sensor)?"
                    r"|how bright is it|read(?: me)?(?: the)? light", t):
        return _reading(link, "light", "a light reading", "The light level is {} out of 1023.")
    if re.fullmatch(r"(?:what(?:'s| is)(?: the)?|read(?: me)?(?: the)?) (?:pot|potentiometer|knob|dial)"
                    r"(?: reading| value| position)?", t):
        return _reading(link, "pot", "a knob reading", "The knob is at {} out of 1023.")

    # --- the RGB light ---
    lamp = r"(?:rgb(?: led| light)?|led(?: light)?|light|lamp)"
    if m := (re.fullmatch(rf"(?:set|make|turn|change|switch|colou?r)(?: the)? {lamp}(?: colou?r)?(?: to)? (?P<c>[a-z]+)", t)
             or re.fullmatch(rf"(?:turn|switch) (?P<c>on|off)(?: the)? {lamp}", t)
             or re.fullmatch(rf"(?:the )?{lamp} (?P<c>on|off)|(?:rgb|led) (?P<c2>[a-z]+)", t)):
        colour = m["c"] or m.groupdict().get("c2")
        if colour in COLORS:
            r, g, b = COLORS[colour]
            return board_line(f"RGB {r} {g} {b}")
    if m := re.fullmatch(r"(?:set|make)(?: the)? (?:rgb|led|light) (?:to )?(?P<r>\d{1,3}) (?P<g>\d{1,3}) (?P<b>\d{1,3})", t):
        vals = [int(m["r"]), int(m["g"]), int(m["b"])]
        if any(v > 255 for v in vals):
            return {"say": "Each colour value has to be from 0 to 255."}
        return board_line(f"RGB {vals[0]} {vals[1]} {vals[2]}")

    # --- the servo ---
    if m := re.fullmatch(r"(?:set|turn|move|rotate|put)(?: the)? servo(?: arm)?(?: to| at)? (?P<a>-?\d{1,4})(?: degrees?|°)?"
                         r"|servo (?:to )?(?P<a2>-?\d{1,4})", t):
        angle = int(m["a"] or m["a2"])
        if not 0 <= angle <= 180:
            return {"say": "The servo only turns from 0 to 180 degrees."}
        return board_line(f"SERVO {angle}")

    # --- the buzzer ---
    if m := re.fullmatch(r"(?:beep|buzz|make a beep|sound the buzzer)"
                         r"(?: at (?P<f>\d{2,5}) ?(?:hz)?)?(?: for (?:(?P<s>\d{1,2}(?:\.\d)?|a) ?s(?:ec(?:ond)?s?)?|(?P<ms>\d{1,5}) ?(?:ms|milliseconds?)))?", t):
        freq = int(m["f"] or 1000)
        ms = int(float(m["s"].replace("a", "1")) * 1000) if m["s"] else int(m["ms"] or 200)
        if not 100 <= freq <= 5000:
            return {"say": "The buzzer tone has to be from 100 to 5000 Hz."}
        if not 10 <= ms <= 2000:
            return {"say": "The beep length has to be from 10 ms to 2 seconds."}
        return board_line(f"BEEP {freq} {ms}")

    # --- the LCD (the words keep their original case) ---
    if m := (re.fullmatch(r"(?:show|display|write|put|say)(?: the words?)? (?P<msg>.+?) on(?: the)? (?:lcd|(?:arduino|board|little|small)(?:'s)? (?:screen|display))(?: screen| display)?", text.strip(), re.I)
             or re.fullmatch(r"lcd[ :,]+(?P<msg>.+)", text.strip(), re.I)):
        return _lcd(m["msg"].strip(" \"'\u201c\u201d"))

    # --- any other named reading the sketch prints (joyx, temp, humidity, …) ---
    if m := re.fullmatch(r"(?:what(?:'s| is)(?: the)?|read(?: me)?(?: the)?) (?P<k>[a-z][a-z0-9_]*)(?: reading| value| level)?", t):
        if m["k"] in link.readings:
            return _reading(link, m["k"], f"a {m['k']} reading", m["k"] + " is {}.")
    return None


def _reading(link, key: str, label: str, fmt: str, gone=None) -> dict:
    if key not in link.readings:
        return {"say": f"The board hasn't sent {label} yet."}
    value = link.readings[key]
    if gone is not None and value == gone[0]:
        say = gone[1]
    else:
        say = fmt.format(round(value, 2) if isinstance(value, float) else value)
    age = round(link.age(key))
    return {"say": say + (f" That was {age} seconds ago; the board has sent nothing newer." if age > 2 else "")}


def _lcd(msg: str) -> dict:
    """Two rows of up to 16 plain characters, split on " / " or |. Refuses anything the little
    screen can't show, rather than cutting it short without saying so."""
    rows = re.split(r"\s+/\s+|\s*\|\s*", msg, maxsplit=1)
    top, bottom = (rows + [""])[:2]
    top, bottom = top.strip(), bottom.strip()
    for row in (top, bottom):
        if not (row.isascii() and row.isprintable()) or "|" in row:
            return {"say": "The LCD shows plain letters and numbers, so I can't put that on it."}
        if len(row) > 16:
            return {"say": f"Each line of the LCD holds 16 characters \u2014 \u201c{row}\u201d is {len(row)}."}
    return board_line(f"LCD|{top}|{bottom}")


def _contact(text: str) -> dict | None:
    """Remember or forget an email address for a name. Hika never guesses one."""
    forget = re.fullmatch(r"forget (?:the )?(?:e?mail(?: address)? (?:for|of) )?"
                          r"(?P<name>[\w .'\u2019-]{1,40}?)(?:['\u2019]s)?(?: e?mail(?: address)?)?", text, re.I)
    if forget and not contacts.ADDRESS.search(text):
        name = forget["name"].strip()
        if contacts.look_up(name):
            contacts.forget(name)
            return {"say": f"Done \u2014 I've forgotten {name}'s email."}
        return None
    found = contacts.ADDRESS.search(text)
    if not found:
        return None
    before = text[:found.start()]
    teach = re.fullmatch(r"(?:remember|save|add|note)?\s*(?:that )?(?P<name>[\w .'\u2019-]{1,40}?)"
                         r"(?:['\u2019]s)?(?: e?mail(?: address)?)?\s*(?:is|are|=|:|as|->)\s*", before, re.I)
    if not teach:
        return None
    name = re.sub(r"^(?:remember|save|add|note)\s+", "", teach["name"].strip(), flags=re.I).strip()
    if not name or name.lower() in ("my", "the", "to", "it", "this", "that", "his", "her", "their", "your"):
        return None
    try:
        contacts.remember(name, found[0])
    except contacts.ContactError as e:
        return {"say": str(e)}
    return {"say": f"Got it \u2014 I'll remember {name}'s email ({found[0]})."}


def _email(text: str) -> dict | None:
    """"write" in the answer means the words still have to be written, by the AI."""
    m = re.fullmatch(r"(?:(?:write|draft|compose|make|start|send|create)(?: me)? (?:an? )?(?:new )?e?mail(?: draft)?"
                     r"|e?mail)\b(.*)", text, re.I)
    if not m:
        return None
    rest = m[1].strip(" :,")
    to = about = body = ""
    if found := re.search(r"\b(?:saying|that says|and say|telling \w+)(?: that)?[ :,]+(.+)$", rest, re.I):
        body, rest = found[1].strip(" \"'“”"), rest[:found.start()].strip(" ,")
    if found := re.search(r"\b(?:about|regarding|asking for|for)\s+(.+)$", rest, re.I):
        about, rest = found[1].strip(), rest[:found.start()].strip(" ,")
    if found := re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", rest):
        to = found[0]
    who = "" if to else re.sub(r"^to\s+", "", rest, flags=re.I).strip()
    if who and not to:
        to = contacts.look_up(who)      # write to people by name
    if len(who.split()) > 4 or not (to or about or body or not rest):
        return None                    # "email is broken" is chat
    need("emails")
    subject = about[:1].upper() + about[1:80]
    if body:
        body = body[:1].upper() + body[1:]
    done = email_offer(to, subject, body)
    if about and not body:
        done["write"] = {"to": to, "who": who, "about": about, "subject": subject}
    if who and not to:                 # a name Hika hasn't been taught
        done["say"] = (f"I don't have an email for {who} yet \u2014 the draft is ready. Tell me "
                       f"\u201c{who} is name@example.com\u201d and I'll remember them, then I can send it.")
    return done


def _side_by_side(text: str) -> dict | None:
    m = (re.fullmatch(r"(?:open|put|show|place|arrange|keep|split|set)(?: up)? (.+?) (?:and|with|next to|beside) (.+?)"
                      r" (?:side by side|side-by-side|next to each other|in split screen|on a split screen)", text, re.I)
         or re.fullmatch(r"(?:open|put|show|place|keep) (.+?) (?:on|to) the left(?: side)?,? (?:and|with) (.+?)"
                         r" (?:on|to) the right(?: side)?", text, re.I))
    if not m:
        return None
    names = []
    for asked in m.groups():
        asked = re.sub(r"^(the|my)\s+|\s+(app|window)$", "", asked, flags=re.I)
        found, sure = _match_app(asked)
        if not found or not sure:
            hint = f" Did you mean {found[0][0]}?" if found else ""
            return {"say": f"I couldn't find an app called {asked}.{hint}"}
        names.append(found[0][0])
    if names[0] == names[1]:
        return {"say": "I can only do that with two different apps for now."}
    return _do(("windows", tuple(names), "windows"))


def _music(text: str) -> dict | None:
    m = re.fullmatch(r"(?:play|put on|start|turn on)(?: me)?(?: some| a| the)? (.+)", text, re.I)
    if not m:
        return None
    asked = m[1].lower()
    kind = re.sub(r"\s+(music|songs?|radio|beats|station|tunes|hits)(\s+(music|radio|station))?$", "", asked)
    if asked in ("music", "songs", "radio", "a song", "something"):
        kind = "pop"
    if kind in radio.KINDS:
        return _do(("radio", kind, "controls"))
    return None


NOT_A_TITLE = re.compile(r"\b(games?|with me|with you|chess|quiz|trick|pretend|riddles?|role|along|dumb|part|it|that|this)\b"
                         r"|^(?:next|previous|last|again|out|over|for|your|my)\b", re.I)


def _video(text: str) -> dict | None:
    """Films and songs by name, played on YouTube."""
    m = re.fullmatch(r"(?:watch|(?:play|show me|put on)(?: me)? (?:a |the |some )?(?:videos?|songs?|movies?|trailers?)"
                     r"(?: called| of| about| on| from| by)?) (.+)", text, re.I)
    if not m:
        named = re.fullmatch(r"(?:play|put on) (.+)", text, re.I)
        if (not named or len(named[1].split()) > 8 or NOT_A_TITLE.search(named[1])):
            return None
        return _do(("video", named[1], "sites"))
    if re.match(r"(out|over|for|your|me|my|it|this|that)\b", m[1], re.I):
        return None
    several = re.search(r"\b(?:videos|songs|movies|trailers)\b", text, re.I)
    return _do(("url", _youtube(m[1]), "sites") if several else ("video", m[1], "sites"))


# Where the last request went, so that "play goat" after "open YouTube" stays there.
_place = {"site": "", "at": 0.0}
REMEMBER = 20 * 60


def _went(address: str) -> None:
    site = next((s for s in ("youtube", "spotify", "google.com") if s in address.partition("?")[0]), "")
    _place.update(site=site, at=time.monotonic())


def _here(text: str) -> dict | None:
    """"Play goat" or "search for cats", on whatever was opened a moment ago."""
    site = _place["site"] if time.monotonic() - _place["at"] < REMEMBER else ""
    text = re.sub(r"\s+(?:on|in) (?:it|there|that)$", "", text, flags=re.I)
    if site and (m := re.fullmatch(r"search(?: for)? (.+)", text, re.I)):
        base = {"youtube": "https://www.youtube.com/results?search_query=",
                "spotify": "https://open.spotify.com/search/"}.get(site, "https://www.google.com/search?q=")
        return _do(("url", base + (quote(m[1]) if site == "spotify" else quote_plus(m[1])), "sites"))
    m = re.fullmatch(r"(?:play|put on|watch)(?: me)?(?: (?:a|the|some))?(?: (?:song|video|music)(?: called| named| about| of| by)?)? (.+)",
                     text, re.I)
    if site not in ("youtube", "spotify") or not m or NOT_A_TITLE.search(m[1]):
        return None
    if site == "youtube":
        return _do(("video", m[1], "sites"))
    done = _do(("url", "https://open.spotify.com/search/" + quote(m[1]), "sites"))
    return done if done.get("choices") else {"say": f"Here's {m[1]} on Spotify. Press play on the one you want."}


HINDI = [(r"(?:youtube|यूट्यूब|यू ट्यूब) (?:par|pe|pr|mein|me|पर|पे|में) (.+?) (?:chala|baja|laga|चला|बजा|लगा)(?: ?do| ?dena|o| ?दो|ओ)?", r"play \1 on youtube"),
         (r"(.+?) (?:chala|baja|laga|चला|बजा|लगा)(?: ?do| ?dena|o| ?दो|ओ)", r"play \1"),
         (r"(.+?) (?:khol|खोल)(?: ?do| ?dena|o| ?दो|ो)", r"open \1")]


def _from_hindi(text: str) -> str:
    """"Goat chalao" and "YouTube kholo", as said in either script."""
    for spoken, plain in HINDI:
        if m := re.fullmatch(spoken, text, re.I):
            return re.sub(r"यूट्यूब|यू ट्यूब", "youtube", m.expand(plain))
    return text


# "Open YouTube and play the song GOAT", "open brave and search for cats"
SITE_FIRST = re.compile(
    r"(?:open|launch|start|go to|visit)(?: up)? (?:the )?(?P<where>youtube|yt|google|brave|chrome|firefox|(?:my |the )?browser)"
    r"(?: app| website)?(?:,| and| then| to)+ (?P<verb>play|put on|watch|search(?: up)?(?: for)?|look up|look for|find)"
    r"(?: me)?(?: (?:a|the|some))?(?: (?:song|video|music|movie|trailer)s?(?: called| named| about| of| by)?)? (?P<what>.+)", re.I)
VERB = r"(?:open|launch|go to|play|turn|set|mute|unmute|pause|lock|search)\b"


def _site_first(text: str) -> dict | None:
    m = SITE_FIRST.fullmatch(text)
    if not m:
        return None
    what = re.sub(r"\s+(?:on|in) (?:it|there|youtube|yt|google)$", "", m["what"], flags=re.I)
    plays = re.match(r"play|put|watch", m["verb"], re.I)
    if plays:
        return _do(("video", what, "sites"))
    youtube = m["where"].lower() in ("youtube", "yt")
    return _do(("url", _youtube(what) if youtube else "https://www.google.com/search?q=" + quote_plus(what), "sites"))


def _both(text: str) -> dict | None:
    """Two requests in one sentence: "set volume to 40 and play lofi"."""
    parts = re.split(rf",? (?:and then|and|then) (?={VERB})", text, flags=re.I)
    if len(parts) != 2 or re.search(r"side[- ]by[- ]side|next to each other|split screen", text, re.I) or not re.match(VERB, parts[0], re.I):
        return None
    first = _one(parts[0])
    if not first or first.get("choices"):
        return first and first | {"say": f"{first['say']}\n\nAsk me for the second part after this."}
    try:
        second = _one(parts[1])
    except ActionError as e:
        second = {"say": str(e)}
    second = second or {"say": f"I couldn't do the second part: {parts[1]}."}
    return first | second | {"say": f"{first['say']} {second['say']}"}


def _first_video(words: str) -> tuple[str, str]:
    """(address, title) of YouTube's best match, or the page of matches and '' when it can't be told."""
    page = _youtube(words)
    if re.search(r"\b(?:videos|songs|movies|trailers)\b", words, re.I):
        return page, ""            # asked for several, so there is something to choose
    try:
        request = urllib.request.Request(page, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en"})
        with urllib.request.urlopen(request, timeout=5) as r:
            html = r.read(3_000_000).decode("utf-8", "replace")
    except (OSError, ValueError):
        return page, ""
    # Advertisements have other names, so they are never picked.
    m = re.search(r'"videoRenderer":\{"videoId":"([\w-]{11})".{0,6000}?"title":\{"runs":\[\{"text":("(?:[^"\\]|\\.)*")', html, re.S)
    if not m:
        return page, ""
    try:
        title = json.loads(m[2])
    except ValueError:
        title = words
    return f"https://www.youtube.com/watch?v={m[1]}", title


def _youtube(words: str) -> str:
    return "https://www.youtube.com/results?search_query=" + quote_plus(words)


def _remind(text: str) -> dict | None:
    """Reminders and timers. Thread shows them, so make sure it is running."""
    if re.search(r"\bremind|\b(?:timer|alarm)s?\b", text, re.I):
        need("reminders")
    done = reminders.understand(text)
    if done and done.pop("set", False) and not thread.wake():
        done["say"] += " But Thread can't run here, so nothing will show it. Keep an eye on the time."
    return done


def _controls(text: str) -> dict | None:
    low = text.lower()
    if m := re.fullmatch(r"(?:set |turn )?(?:the )?volume (?:to |at )?(\d{1,3}) ?(?:%|percent)?", low):
        return _do(("control", m[1], "controls"))
    rules = {
        "louder": r"(turn |put )?(up )?(the )?(volume|sound|music) up|(turn up|raise|increase) the (volume|sound|music)|louder",
        "quieter": r"(turn |put )?(the )?(volume|sound|music) down|(turn down|lower|decrease) the (volume|sound|music)|quieter",
        "mute": r"mute( the)?( sound| volume| music)?",
        "unmute": r"unmute( the)?( sound| volume| music)?",
        "Pause": r"(pause|stop|turn off) (the |this )?(music|song|video|radio)",
        "Play": r"(play|resume) (the |my )?(music|song)",
        "Next": r"(play |skip to )?(the )?next (song|track|station)|skip (the |this )?(song|track|station)|(change|switch) (the )?station",
        "Previous": r"(play |go back to )?(the )?(previous|last) (song|track)",
        "lock": r"lock (the |my )?(screen|computer|laptop|pc)",
    }
    for what, rule in rules.items():
        if re.fullmatch(rule, low):
            return _do(("control", what, "controls"))
    return None


def _web_search(text: str) -> dict | None:
    m = (re.fullmatch(r"(?:search|look up|find|play) (.+) on (youtube|google)", text, re.I)
         or re.fullmatch(r"search (?P<s>youtube|google|the web) for (?P<q>.+)", text, re.I))
    if not m:
        return None
    site, query = (m["s"], m["q"]) if "s" in m.groupdict() else (m[2], m[1])
    if site.lower() == "youtube" and re.match("play", text, re.I):
        return _do(("video", query, "sites"))
    base = ("https://www.youtube.com/results?search_query=" if site.lower() == "youtube"
            else "https://www.google.com/search?q=")
    return _do(("url", base + quote_plus(query), "sites"))


def _known_site(word: str) -> str | None:
    """A website for one word, forgiving a small typo or a nickname (yt, insta)."""
    key = _plain(word)
    if key in SITES:
        return SITES[key]
    if key in SITE_ALIAS:
        return SITES[SITE_ALIAS[key]]
    near = difflib.get_close_matches(key, SITES, n=1, cutoff=0.8) if len(key) >= 4 else []
    return SITES[near[0]] if near else None

def _site_url(bare: str) -> str | None:
    """Open a known site even with extra words after it ("youtube fast", "insta pls")."""
    if url := _known_site(bare):
        return url
    words = bare.split()
    if len(words) > 1:
        first = _plain(words[0])
        if first != "google" and (first in SITES or first in SITE_ALIAS):
            return SITES.get(first) or SITES[SITE_ALIAS[first]]
    return None

def _open(text: str) -> dict | None:
    m = re.fullmatch(r"(open|launch|start|run|go to|visit)(?: up)? (.+)", text, re.I)
    if not m:
        return None
    verb, target = m[1].lower(), m[2]
    # "open Instagram and message Sam": do the part that is possible, and say so.
    rest = re.search(r"\s+and\s+(message|send|text|dm|tell|write|post|reply)\b.*", target, re.I)
    target = target[:rest.start()] if rest else target
    target = re.sub(r"^(the|my|a|an)\s+", "", target, flags=re.I)
    bare = re.sub(r"\s+(app|application|program|website|site)$", "", target, flags=re.I)

    done = _open_target(verb, target, bare)
    if done and rest and done["say"].startswith("Opening"):
        done["say"] += " I can't send messages for you yet, so that part is yours."
    return done


def _open_target(verb: str, target: str, bare: str) -> dict | None:
    if target.startswith(("~", "/")):
        path = Path(target).expanduser()
        return (_do(("path", str(path), "files")) if path.exists()
                else {"say": f"There is nothing at {target}."})
    ending = target.lower().rpartition(".")[2]
    if re.fullmatch(r"https?://\S+", target) or (
            ending not in FILE_ENDINGS
            and re.fullmatch(r"([a-z0-9-]+\.)+[a-z]{2,}(:\d+)?(/\S*)?", target, re.I)):
        return _do(("url", target if "://" in target else "https://" + target, "sites"))
    if folder := _folder(target):
        return _do(("path", str(folder), "files"))

    matches, sure = _match_app(bare)
    if matches and sure:
        return _do(("app", matches[0][:2], "apps"))
    if site := _site_url(bare):
        return _do(("url", site, "sites"))
    if verb not in ("open", "launch"):
        return None           # "start a story" and "run me through it" are chat
    if len(matches) == 1:
        return _ask(f"Did you mean {matches[0][0]}?", f"Open {matches[0][0]}",
                    ("app", matches[0][:2], "apps", "yes"))
    if matches:
        return {"say": "Which one?", "choices": [
            _offer(a[0], ("app", a[:2], "apps")) for a in matches]}
    words = [w for w in re.findall(r"[\w.-]+", target.lower()) if w not in FILLER]
    if words and len(target.split()) <= 5:
        if permissions()["files"] == "off":
            return {"say": f"I couldn't find an app called {bare}."}
        hits, _ = search(words, set(), HOME)
        same = [p for p in hits if target.lower() in (p.name.lower(), p.stem.lower())]
        if len(same) == 1:
            return _do(("path", str(same[0]), "files"))
        if hits:
            return _show_results(words, set(), HOME, target)
        return {"say": f"I couldn't find an app, file or folder called {bare}."}
    return None


def _find(text: str) -> dict | None:
    m = re.fullmatch(r"(?:find|search for|look for|locate|show me(?= my )|where is|where are|where's) (.+)",
                     text, re.I)
    if not m:
        return None
    asked, where = m[1], HOME
    if inside := re.search(r"\s+(?:in|on|from) (?:the |my )?(\w+)(?: folder)?$", asked, re.I):
        if folder := _folder(inside[1]):
            asked, where = asked[:inside.start()], folder
    words = re.findall(r"[\w.-]+", asked.lower())
    kinds = [t for w in words if (t := w.rstrip("s") if w not in TYPES else w) in TYPES]
    # Without a sign that a file is meant ("find me a recipe"), leave it to the chat.
    hinted = (kinds or where != HOME or {"file", "files", "folder", "folders"} & set(words)
              or any(w.rpartition(".")[1] and w.rpartition(".")[2] in FILE_ENDINGS for w in words)
              or re.match(r"my\s", asked, re.I)
              or re.search(r"\b(computer|laptop|pc|disk)$", asked, re.I))
    if not hinted:
        return None
    if permissions()["files"] == "off":
        return {"say": f"{LABELS['files']} is turned off in Settings."}
    terms = [w for w in words if w not in FILLER and w not in TYPES
             and w.rstrip("s") not in TYPES]
    endings = {e for k in kinds for e in TYPES[k].split()}
    if not terms and not endings:
        return None
    return _show_results(terms, endings, where, re.sub(r"^my\s", "your ", asked, flags=re.I))
