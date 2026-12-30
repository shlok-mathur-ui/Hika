"""Answers the app works out itself: instant, exact and without the internet."""
from __future__ import annotations

import ast
import json
import operator
import re
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

CITIES = {
    "london": "Europe/London", "paris": "Europe/Paris", "berlin": "Europe/Berlin", "madrid": "Europe/Madrid",
    "rome": "Europe/Rome", "amsterdam": "Europe/Amsterdam", "moscow": "Europe/Moscow", "dubai": "Asia/Dubai",
    "istanbul": "Europe/Istanbul", "athens": "Europe/Athens", "zurich": "Europe/Zurich", "lisbon": "Europe/Lisbon",
    "new york": "America/New_York", "nyc": "America/New_York", "washington": "America/New_York",
    "chicago": "America/Chicago", "denver": "America/Denver", "los angeles": "America/Los_Angeles",
    "la": "America/Los_Angeles", "san francisco": "America/Los_Angeles", "seattle": "America/Los_Angeles",
    "toronto": "America/Toronto", "mexico city": "America/Mexico_City", "sao paulo": "America/Sao_Paulo",
    "tokyo": "Asia/Tokyo", "osaka": "Asia/Tokyo", "seoul": "Asia/Seoul", "beijing": "Asia/Shanghai",
    "shanghai": "Asia/Shanghai", "hong kong": "Asia/Hong_Kong", "singapore": "Asia/Singapore",
    "bangkok": "Asia/Bangkok", "jakarta": "Asia/Jakarta", "sydney": "Australia/Sydney",
    "melbourne": "Australia/Melbourne", "auckland": "Pacific/Auckland",
    "delhi": "Asia/Kolkata", "new delhi": "Asia/Kolkata", "mumbai": "Asia/Kolkata", "bangalore": "Asia/Kolkata",
    "bengaluru": "Asia/Kolkata", "kolkata": "Asia/Kolkata", "chennai": "Asia/Kolkata", "hyderabad": "Asia/Kolkata",
    "pune": "Asia/Kolkata", "karachi": "Asia/Karachi", "dhaka": "Asia/Dhaka", "kathmandu": "Asia/Kathmandu",
    "cairo": "Africa/Cairo", "lagos": "Africa/Lagos", "nairobi": "Africa/Nairobi", "johannesburg": "Africa/Johannesburg",
    # countries, mapped to a representative time
    "india": "Asia/Kolkata", "japan": "Asia/Tokyo", "china": "Asia/Shanghai", "uk": "Europe/London",
    "england": "Europe/London", "france": "Europe/Paris", "germany": "Europe/Berlin", "australia": "Australia/Sydney",
    "russia": "Europe/Moscow", "uae": "Asia/Dubai", "pakistan": "Asia/Karachi",
}
DOES = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod,
        ast.USub: operator.neg, ast.UAdd: operator.pos}
WORDS = [(r"\bmultiplied by\b|\btimes\b|×", "*"), (r"\bdivided by\b|\bover\b|÷", "/"),
         (r"\bplus\b", "+"), (r"\bminus\b|−", "-"), (r"\bsquared\b", "**2"), (r"\bcubed\b", "**3"),
         (r"\bto the power of\b|\^", "**"), (r"(?<=\d)\s*x\s*(?=[\d(])", "*"),
         (r"(\d+(?:\.\d+)?)\s*(?:%|percent) of\b", r"\1/100*")]
# (group, how many of the group's first unit)
UNITS = {"mm": ("length", .001), "cm": ("length", .01), "m": ("length", 1), "km": ("length", 1000),
         "inch": ("length", .0254), "foot": ("length", .3048), "yard": ("length", .9144),
         "mile": ("length", 1609.344), "g": ("weight", 1), "kg": ("weight", 1000),
         "ounce": ("weight", 28.349523125), "pound": ("weight", 453.59237),
         "ml": ("volume", .001), "litre": ("volume", 1),
         "c": ("heat", 0), "f": ("heat", 0)}
NAMES = {"inches": "inch", "in": "inch", "feet": "foot", "ft": "foot", "yards": "yard", "miles": "mile",
         "metre": "m", "metres": "m", "meter": "m", "meters": "m", "kilometre": "km", "kilometres": "km",
         "kilometer": "km", "kilometers": "km", "kms": "km", "centimetres": "cm", "centimeters": "cm",
         "centimetre": "cm", "centimeter": "cm", "millimetres": "mm", "millimeters": "mm",
         "gram": "g", "grams": "g", "kilogram": "kg", "kilograms": "kg", "kilos": "kg", "kgs": "kg",
         "ounces": "ounce", "oz": "ounce", "pounds": "pound", "lb": "pound", "lbs": "pound",
         "litres": "litre", "liter": "litre", "liters": "litre", "l": "litre", "millilitres": "ml",
         "milliliters": "ml", "celsius": "c", "fahrenheit": "f", "degrees celsius": "c",
         "degrees fahrenheit": "f", "°c": "c", "°f": "f"}
SHOWN = {"c": "°C", "f": "°F", "inch": "inches", "foot": "feet", "yard": "yards", "mile": "miles",
         "ounce": "ounces", "pound": "pounds", "litre": "litres"}


def _work(node):
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value
    if isinstance(node, ast.UnaryOp) and type(node.op) in DOES:
        return DOES[type(node.op)](_work(node.operand))
    if isinstance(node, ast.BinOp) and type(node.op) in DOES:
        a, b = _work(node.left), _work(node.right)
        if isinstance(node.op, ast.Pow) and (abs(b) > 64 or abs(a) > 1e6):
            raise ValueError
        return DOES[type(node.op)](a, b)
    raise ValueError


def _say(number) -> str:
    if isinstance(number, complex) or abs(number) > 1e15:
        raise ValueError
    number = round(number, 4) if abs(number) >= .01 else float(f"{number:.3g}")
    return f"{number:,.4f}".rstrip("0").rstrip(".") if abs(number) >= .001 or not number else f"{number:g}"


def _sum(text: str) -> str:
    for words, sign in WORDS:
        text = re.sub(words, sign, text)
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text).strip(" =")
    # A lone "2026-12" or "24/7" is more likely a date or a phrase than a sum.
    if (len(text) > 80 or not re.fullmatch(r"[\d\s.+\-*/()%]+", text)
            or not re.search(r"\d\s*[-+*/%]", text)):
        return ""
    return text


def answer(text: str, now: datetime | None = None) -> str:
    """The answer in words, or '' when this is not something simple."""
    now = now or datetime.now()
    low = text.lower().replace("’", "'").strip(" ?.!")
    if re.fullmatch(r"(what time is it|what's the time|what is the time|the time|time)( right| now| right now)*", low):
        return f"It's {now:%-I:%M %p}."
    if m := re.fullmatch(r"(?:what(?:'s| is)?(?: the)? )?time (?:in|at) ([a-z][a-z .'-]{1,30})", low):
        zone = CITIES.get(re.sub(r"\s+", " ", m[1].strip()))
        if zone:
            try:
                there = now.astimezone(ZoneInfo(zone))
            except ZoneInfoNotFoundError:
                return ""
            return f"It's {there:%-I:%M %p} in {m[1].strip().title()} ({there:%A})."
        return ""
    if m := re.fullmatch(r"(?:what's|what is|what) (?:the )?(date|day)(?: is it| is)?(?: (today|tomorrow|yesterday))?", low):
        day = now + timedelta(days={"tomorrow": 1, "yesterday": -1}.get(m[2], 0))
        return f"{(m[2] or 'today').capitalize()} {'was' if m[2] == 'yesterday' else 'is'} {day:%A, %-d %B %Y}."
    asked = re.match(r"(?:what's|what is|how much is|calculate|work out|convert)\s+", low)
    rest = low[asked.end():] if asked else low
    number = r"(-?[\d,]*\.?\d+)"
    if (m := re.fullmatch(number + r"\s*([a-z° ]+?)\s+(?:in|to|into|as)\s+([a-z° ]+)", rest)) or (
            m := re.fullmatch(r"how many ([a-z]+) (?:are |is )?(?:in|are in|is) " + number + r"\s*([a-z° ]+)", low)):
        amount, a, b = (m[2], m[3], m[1]) if low.startswith("how many") else (m[1], m[2], m[3])
        a, b = (NAMES.get(u.strip(), u.strip()) for u in (a, b))
        if a in UNITS and b in UNITS and UNITS[a][0] == UNITS[b][0]:
            amount = float(amount.replace(",", ""))
            if UNITS[a][0] == "heat":
                done = amount if a == b else amount * 9 / 5 + 32 if a == "c" else (amount - 32) * 5 / 9
            else:
                done = amount * UNITS[a][1] / UNITS[b][1]
            return f"{_say(amount)} {SHOWN.get(a, a)} is {_say(done)} {SHOWN.get(b, b)}."
    if not (sum_ := _sum(rest)) or (not asked and re.fullmatch(r"\d+([-/]\d+)+", sum_)):
        return ""
    try:
        return f"That's {_say(_work(ast.parse(sum_.strip(), mode='eval').body))}."
    except ZeroDivisionError:
        return "Nothing can be divided by zero."
    except (ValueError, SyntaxError, OverflowError, TypeError, RecursionError):
        return ""


CHAT = [
    (r"(hi+|hey+|hello+|helo|yo+|hola|namaste|hi there|hello there|hey there)", "Hi! What can I do for you?"),
    (r"good (morning|afternoon|evening)", "Good {0}! What can I do for you?"),
    (r"good ?night", "Good night! Sleep well."),
    (r"(how are you|how are you doing|how's it going|how is it going|what's up|whats up|sup)( today)?",
     "I'm doing well, thanks. How about you?"),
    (r"(?:kaise ho|kya haal hai|kaisa hai)(?: bhai| yaar)?", "Main badhiya hoon! Aap kaise ho?"),
    (r"(?:i'm |i am |im )(?:good|fine|great|doing well|okay|ok)(?: too)?(?: thanks| thank you)?",
     "Good to hear! What shall we do?"),
    (r"(ok+|okay|k|cool|nice|great|awesome|wow|perfect|alright|got it|hm+|lol|haha+)", "Okay! Tell me when you need something."),
    (r"(thanks|thank you|thankyou|thx|ty|thanks a lot|thank you so much)", "You're welcome!"),
    (r"(bye|goodbye|bye bye|see you|see you later|see ya)", "Bye! Talk soon."),
    (r"(who are you|what's your name|what is your name)", "I'm {name}."),
]


def chat(text: str, name: str) -> str:
    """A reply to a greeting and the like, or ''. Nothing here needs an AI."""
    low = re.sub(r"\s+", " ", text.lower().replace("’", "'")).strip(" ?.!,")
    low = re.sub(rf"[ ,]+{re.escape(name.lower())}$", "", low)
    for pattern, reply in CHAT:
        if m := re.fullmatch(pattern, low):
            return reply.format(m[1] if m.lastindex else "", name=name)
    return ""


def asks_maker(text: str) -> bool:
    """True for "who made you?", in English, Hindi or Hindi in English letters."""
    low = re.sub(r"\s+", " ", text.lower().replace("’", "'")).strip(" ?.!।")
    made = r"(?:made|created|built|developed|designed|programmed|coded|invented|trained)"
    you = r"(?:you|u|hika|this app|this|this assistant)"
    return bool(re.search(rf"\bwho (?:has |have |had |actually |really )?{made} {you}(?: up)?$"
                          rf"|\bwho (?:are|were|is|was) {you} (?:being )?{made} by$"
                          rf"|\b(?:who is|who's|who are|name) (?:of )?(?:your|hika's) (?:creators?|makers?|developers?|owner|inventor|boss)$"
                          rf"|^your (?:creator|maker|developer)(?:'s name)?$"
                          r"|\b(?:tumhe|tumhen|tumko|aapko|aap ko|tujhe) (?:kisne|kis ne) (?:banaya|bnaya)"
                          r"|(?:तुम्हें|तुमको|आपको|तुझे) किसने बनाया", low))


_YOU = r"(?:you|u|ya)"
_ARE = r"(?:are|r)"
_AI = r"(?:chat ?gpt|gpt[\w.-]*|open ?ai|nemotron|nvidia|gemini|google|claude|anthropic|llama|meta|siri|alexa|copilot|jarvis|dexter|mitsu)"
ABOUT_HIM = {
    "name": rf"(?:who|what) {_ARE} {_YOU}(?: exactly| really)?|who's this|who is this|who am i (?:talking|speaking|chatting) (?:to|with)"
            r"|(?:what's|what is|whats|what|wats|tell me|say)? ?(?:your|ur|yr|you'?re) (?:real |full |actual )?name(?: please)?"
            r"|(?:do you|do u) have a name|what (?:should|can|do) i call (?:you|u)"
            r"|(?:please |can you |could you )?(?:introduce|describe) (?:yourself|urself)(?: to me)?|tell me (?:something )?about (?:yourself|urself|you|u)"
            r"|(?:tum|aap|tu) (?:kaun|kon|koun) (?:ho|hai|hain)|(?:tumhara|tumara|aapka|apka|tera) (?:naam|nam)(?: kya)?(?: hai| h)?|apna (?:naam|nam) (?:batao|bata do|bolo)"
            r"|(?:तुम|आप|तू) कौन (?:हो|है|हैं)|(?:तुम्हारा|आपका|तेरा) नाम(?: क्या)?(?: है)?|अपना (?:नाम|परिचय) (?:बताओ|बताइए|दो|दीजिए)|अपने बारे में (?:कुछ )?(?:बताओ|बताइए)",
    "model": rf"{_ARE} {_YOU} (?:really |actually |just |based on |using |made by |created by |from |an? )*{_AI}(?: or not)?"
             rf"|(?:what|which) (?:ai|llm|language|gpt)?\s?(?:model|ai|llm) (?:{_ARE} {_YOU}|do {_YOU} use|is this|{_ARE} {_YOU} using|{_ARE} {_YOU} based on)"
             rf"|what (?:are|r) {_YOU} (?:based|running|built) on|(?:are|r) {_YOU} (?:an? )?(?:ai|bot|robot|human|real(?: person)?)",
}


def about_him(text: str) -> str:
    """name, maker or model when someone asks Hika about himself, else ''."""
    if asks_maker(text):
        return "maker"
    low = re.sub(r"\s+", " ", text.lower().replace("’", "'")).strip(" ?.!,।")
    low = re.sub(r"^(?:(?:hey|hi|hello|ok|okay|so|but|and|bro|brother|bhai|hika|then|suno|अरे|हीका|हिका)[ ,]+)+", "", low)
    low = re.sub(r"[ ,]+(?:hika|bro|brother|bhai|man|dude|buddy|then|please|हिका|हीका)$", "", low)
    if re.fullmatch(rf"who (?:owns|runs) {_YOU}", low):
        return "maker"
    return next((what for what, ways in ABOUT_HIM.items() if re.fullmatch(ways, low)), "")


# An AI service's model talking about itself: "My name is Nemotron", "I was made by NVIDIA".
_NAMES = r"(?:nemotron|chat ?gpt|gpt-?\d[\w.-]*|gemini|claude|llama|mistral|qwen|deepseek|नेमोट्रॉन|नेमोट्रोन|चैटजीपीटी)"
_FIRMS = r"(?:nvidia|open ?ai|google|anthropic|meta(?: ai)?|mistral|alibaba|deepseek|pollinations|एनवीडिया|एनविडिया|ओपनएआई|गूगल)"
_PLAIN = r"(?:an?|the|large|small|language|model|ai|assistant|called|named|known|as|chatbot|virtual|helpful|based|on|,|powered|by|just|actually|part|of)"
WRONG_SELF = re.compile(
    rf"\b(?:my name is|i am|i'm|i’m|this is|call me)(?: {_PLAIN})*,? (?:{_FIRMS}(?:'s|’s)? )?{_NAMES}\b"
    rf"|\b(?:i|i'm|i’m|me|model|assistant|chatbot|my \w+)\b[^.!?]{{0,60}}\b(?:made|created|built|developed|trained|designed|provided)(?: \w+)? by\b[^.!?]{{0,40}}\b{_FIRMS}"
    rf"|\b{_FIRMS}\b[^.!?]{{0,40}}\b(?:made|created|built|developed|trained|designed) me\b"
    rf"|(?:मेरा नाम|मैं|मुझे)[^।!?]{{0,60}}(?:{_NAMES}|{_FIRMS})[^।!?]{{0,40}}(?:है|हूँ|हूं|बनाया|विकसित)", re.I)


def own_words(pieces, right: str):
    """Passes a reply on as it comes, but never lets the AI service's model introduce itself:
    the first such sentence becomes right, any more are left out."""
    held, said, open_ = "", False, True      # open_: at the start of a sentence, not yet judged
    end = re.compile(r"[.!?।](?=\s)|\n")
    first = re.compile(r"\s*[*_\"'“]*(?:i\b|i['’]|my\b|this is|as\b|call me|hello|hi\b|hey|sure|yes|no\b|well|मैं|मेरा|मुझे|नमस्ते|"
                       rf"{_FIRMS}|{_NAMES})", re.I)

    def judge(sentence):
        nonlocal said
        if not WRONG_SELF.search(sentence):
            return sentence
        space = re.match(r"\s*", sentence)[0]
        already, said = said, True
        return "" if already else space + right
    for piece in pieces:
        held += piece
        while held:
            stop = end.search(held)
            if open_ and not stop:
                if len(held.strip()) < 14 or first.match(held) and len(held) < 400:
                    break                      # wait for more before showing it
                open_ = False
            if stop:
                sentence, held = held[:stop.end()], held[stop.end():]
                out = judge(sentence) if open_ else sentence
                open_ = True
            else:
                out, held = held, ""
            if out:
                yield out
    if held and (out := judge(held) if open_ else held):
        yield out


WIKIPEDIA = "https://en.wikipedia.org/w/api.php?"
# "What is wrong?" and "who is he?" are about the talk, not about an article.
TALK = set("""i me my mine we us our you your he him his she her it its they them their this that these those there here
    one someone anyone everyone nobody up new wrong right good bad better best next left missing different real true
    happening going today tomorrow tonight now latest current first last same more most available online""".split())


def topic(text: str) -> str:
    """The subject of a plain "what is a volcano" or "who is Ada Lovelace", or ''."""
    asked = re.fullmatch(r"(?:what's|what is|what are|who's|who is|who was|tell me about) (an? )?(.+)",
                         re.sub(r"\s+", " ", text.lower().replace("’", "'")).strip(" ?.!"))
    if not asked:
        return ""
    words = asked[2].split()
    # "The president of India" or "the weather" needs a fresh or worked-out answer, so the AI gets it.
    if len(words) > 4 or TALK & set(words) or {"the", "of", "in", "for", "and", "or", "vs", "to", "at", "on", "with"} & set(words):
        return ""
    return asked[2] if re.fullmatch(r"[\w .'+#-]{2,60}", asked[2]) else ""


def look_up(subject: str) -> str:
    """The first two sentences of the Wikipedia article with exactly this name, or ''."""
    query = {"action": "query", "format": "json", "formatversion": 2, "generator": "prefixsearch",
             "gpssearch": subject, "gpslimit": 1, "redirects": 1, "prop": "extracts|pageprops",
             "ppprop": "disambiguation", "exintro": 1, "explaintext": 1, "exsentences": 2}
    try:
        request = urllib.request.Request(WIKIPEDIA + urllib.parse.urlencode(query),
                                         headers={"User-Agent": "DesktopAssistant/1.0"})
        with urllib.request.urlopen(request, timeout=2.5) as r:
            found = json.load(r)["query"]
        page = found["pages"][0]
        names = {page["title"].lower()} | {r["from"].lower() for r in found.get("redirects", [])}
        words = re.sub(r"\s+", " ", page.get("extract", "")).strip()
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
        return ""
    if subject.lower() not in names or "pageprops" in page or page["title"].startswith("List of") or len(words) < 40:
        return ""
    return words
