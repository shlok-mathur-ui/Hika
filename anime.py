"""Anime flavour: when the person switches language mid-chat, Hika reacts to the
'power-up', like a character in a fight who senses the other side getting serious."""
import re
import itertools

# Script ranges that clearly mark a language. (start, end, language)
SCRIPTS = [
    (0x3040, 0x30FF, "Japanese"),   # hiragana + katakana
    (0xAC00, 0xD7A3, "Korean"),
    (0x0400, 0x04FF, "Russian"),
    (0x0600, 0x06FF, "Arabic"),
    (0x0900, 0x097F, "Hindi"),
    (0x0980, 0x09FF, "Bengali"),
    (0x0B80, 0x0BFF, "Tamil"),
    (0x0C00, 0x0C7F, "Telugu"),
    (0x0E00, 0x0E7F, "Thai"),
    (0x0590, 0x05FF, "Hebrew"),
    (0x0370, 0x03FF, "Greek"),
]
HAN = (0x4E00, 0x9FFF)   # shared Han characters; kana tells Japanese from Chinese

# Romaji / loanwords that give Japanese away even in plain letters.
ROMAJI = re.compile(
    r"\b(yowai|tsuyoi|baka|nani|sugoi|kawaii|senpai|sensei|arigatou|ohayou?|"
    r"konnichiwa|konbanwa|sayonara|kowai|yamete|yamero|daijoubu|nakama|kakkoii|"
    r"ganbatte|itadakimasu|moshi|desu|[a-z]+-(kun|chan|sama|senpai))\b", re.I)


def detect(text: str) -> str:
    """Name the language of a line of text, or 'English' when nothing else fits."""
    counts: dict[str, int] = {}
    han = kana = 0
    for ch in text:
        o = ord(ch)
        if HAN[0] <= o <= HAN[1]:
            han += 1
            continue
        for lo, hi, name in SCRIPTS:
            if lo <= o <= hi:
                counts[name] = counts.get(name, 0) + 1
                if name == "Japanese":
                    kana += 1
                break
    if counts:
        return max(counts, key=counts.get)
    if han:
        return "Japanese" if kana else "Chinese"
    if ROMAJI.search(text):
        return "Japanese"
    return "English"


LINES = [
    "Nani?! A {lang} shift\u2026 the power's rising. I feel it \u2014 you've leveled up. \U0001F525",
    "Huh\u2014! You switched to {lang}. Heh. So you're getting serious. That means you're stronger. \u26A1",
    "Oho, {lang} now? Someone's powering up. Fine \u2014 I'll match your energy. \U0001F338",
    "Tch\u2026 a {lang} shift in the middle of this? Your strength just climbed. I won't fall behind. \U0001F4A5",
]
_turn = itertools.count()


def _user_texts(messages) -> list[str]:
    out = []
    if isinstance(messages, list):
        for m in messages:
            if isinstance(m, dict) and m.get("role") == "user" and isinstance(m.get("content"), str):
                out.append(m["content"])
    return out


def shift(messages) -> str | None:
    """A one-line anime reaction when the latest message switches to a new language.
    Stays quiet in English and when the language hasn't changed, so it only fires on
    the moment of the switch."""
    texts = _user_texts(messages)
    if not texts:
        return None
    now = detect(texts[-1])
    if now == "English":
        return None
    before = detect(texts[-2]) if len(texts) > 1 else "English"
    if now == before:
        return None
    return LINES[next(_turn) % len(LINES)].format(lang=now)

MOODS = [
    (re.compile(r"^(?:hi+|hey+|hello+|yo+|sup|howdy|good (?:morning|evening|afternoon))\b.{0,20}$", re.I),
     ["Yo! Ready when you are. \u26A1", "Hey! Let's make something happen. \U0001F525",
      "There you are. What's the mission? \u2728"]),
    (re.compile(r"^(?:thanks?|thank you|thx|ty|cheers|much appreciated)\b.{0,20}$", re.I),
     ["Heh, anytime. \U0001F60E", "No sweat. \U0001F338", "Hmph \u2014 that's what I'm here for. \U0001F31F"]),
    (re.compile(r"^(?:good ?night|night|bye+|see ya|see you|later|cya)\b.{0,15}$", re.I),
     ["Catch you later. \U0001F319", "Rest up \u2014 we go again tomorrow. \u2728"]),
    (re.compile(r"(?:you(?:'re| are) (?:the best|amazing|awesome|great)|well done|good job|nice (?:one|work)|love (?:it|you))", re.I),
     ["Hmph. Of course. \u2026but thanks. \U0001F338", "Heh. I know. \U0001F60E"]),
    (re.compile(r"(?:let'?s go+|awesome|amazing|so cool|epic|incredible|wow+|yess+|woo+)", re.I),
     ["That's the spirit! \U0001F525", "Now we're talking. \u26A1", "Yosh! \U0001F4A5"]),
    (re.compile(r"(?:ugh+|argh+|come on|seriously\?|so annoying|i'?m (?:tired|stuck|frustrated|stressed))", re.I),
     ["Easy \u2014 we've got this. Deep breath. \U0001F319", "Tch. We'll crack it together. \U0001F4AA"]),
]
_mood_turn = itertools.count()


def mood(text: str) -> str | None:
    """A short in-character aside for a clear greeting, thanks, or burst of feeling.
    Stays quiet on ordinary requests (over 60 characters) so it never talks over the answer."""
    if not isinstance(text, str):
        return None
    line = text.strip()
    if not line or len(line) > 60:
        return None
    for pattern, lines in MOODS:
        if pattern.search(line):
            return lines[next(_mood_turn) % len(lines)]
    return None

