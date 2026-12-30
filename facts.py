"""Quick answers that need fresh facts: weather, news, money, word meanings, and a little chance.

All of it is free and without keys: Open-Meteo, BBC News, Frankfurter and Free Dictionary.
Only the city, the subject or the word is sent. None when the question is not one of these.
"""
from __future__ import annotations

import json
import random
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date

import stats

SKY = [(0, "clear"), (2, "partly cloudy"), (3, "cloudy"), (48, "foggy"), (57, "drizzling"), (67, "raining"),
       (77, "snowing"), (82, "showery"), (86, "snowy"), (99, "stormy")]
FEEDS = {"": "news/rss.xml", "world": "news/world/rss.xml", "india": "news/world/asia/india/rss.xml",
         "tech": "news/technology/rss.xml", "business": "news/business/rss.xml", "sport": "sport/rss.xml",
         "cricket": "sport/cricket/rss.xml", "football": "sport/football/rss.xml",
         "science": "news/science_and_environment/rss.xml", "health": "news/health/rss.xml",
         "entertainment": "news/entertainment_and_arts/rss.xml"}
SUBJECTS = {"indian": "india", "technology": "tech", "sports": "sport", "global": "world", "international": "world"}
MONEY = {"$": "USD", "₹": "INR", "€": "EUR", "£": "GBP", "¥": "JPY", "dollar": "USD", "us dollar": "USD", "buck": "USD",
         "rupee": "INR", "indian rupee": "INR", "rs": "INR", "euro": "EUR", "pound": "GBP", "british pound": "GBP", "yen": "JPY",
         "yuan": "CNY", "won": "KRW", "franc": "CHF", "swiss franc": "CHF", "australian dollar": "AUD", "canadian dollar": "CAD",
         "singapore dollar": "SGD", "ringgit": "MYR", "baht": "THB", "rand": "ZAR", "lira": "TRY", "real": "BRL", "peso": "MXN"}
COINS = {"bitcoin": "bitcoin", "btc": "bitcoin", "ethereum": "ethereum", "eth": "ethereum",
         "dogecoin": "dogecoin", "doge": "dogecoin", "solana": "solana", "sol": "solana",
         "cardano": "cardano", "ada": "cardano", "ripple": "ripple", "xrp": "ripple",
         "litecoin": "litecoin", "ltc": "litecoin", "polygon": "matic-network", "matic": "matic-network",
         "binance coin": "binancecoin", "bnb": "binancecoin", "tron": "tron", "trx": "tron",
         "polkadot": "polkadot", "dot": "polkadot", "avalanche": "avalanche-2", "avax": "avalanche-2"}
VS = {"usd": "$", "dollars": "$", "inr": "₹", "rupees": "₹", "eur": "€", "euros": "€",
      "gbp": "£", "pounds": "£", "jpy": "¥", "yen": "¥"}
DAYS = {"christmas": (12, 25), "new year": (1, 1), "new years": (1, 1), "new year's": (1, 1), "halloween": (10, 31),
        "valentine's day": (2, 14), "valentines day": (2, 14), "independence day": (8, 15), "republic day": (1, 26)}
MONTHS = "january february march april may june july august september october november december".split()
OFF = {"say": "Looking things up online is turned off in Settings."}
_rates: dict = {}


def _get(address: str, seconds: float = 6) -> bytes:
    request = urllib.request.Request(address, headers={"User-Agent": "DesktopAssistant/1.0"})
    with urllib.request.urlopen(request, timeout=seconds) as r:
        return r.read(2_000_000)


def answer(text: str, place: dict | None = None, online: bool = True) -> dict | None:
    low = re.sub(r"\s+", " ", text.lower().replace("’", "'")).strip(" ?.!")
    if said := _chance(low) or _computer(low) or _days_until(low):
        return {"say": said}
    for ask, problem in ((_weather, "The weather service"), (_news, "BBC News"), (_money, "The exchange rate service"), (_crypto, "CoinGecko"), (_meaning, "")):
        try:
            said = ask(low, place) if online else ask(low, place, True)
        except (OSError, ValueError, KeyError, IndexError, TypeError, ET.ParseError):
            return {"say": f"{problem} didn't answer. Try again in a moment."} if problem else None
        if said:
            return OFF if said is True else {"say": said}
    return None


# ---- needs the internet. With only_ask they say True instead of looking it up. ----

_WHEN = r"(?: (today|tomorrow|now|right now|outside))*"


def _weather(low: str, place, only_ask=False):
    m = (re.fullmatch(r"(?:(?:what's|what is|how's|how is|show|show me|tell me|check|give me) )?(?:the |today's )?"
                      rf"(?:weather|temperature|weather forecast|forecast)(?: like)?{_WHEN}(?: (?:in|at|for|of) (?P<city>.+?))?{_WHEN}", low)
         or re.fullmatch(rf"(?:will it|is it going to|is it) rain(?:ing)?{_WHEN}(?: in (?P<city>.+?))?{_WHEN}", low)
         or re.fullmatch(rf"how (?:hot|cold|warm) is it{_WHEN}(?: in (?P<city>.+?))?{_WHEN}", low))
    if not m:
        return None
    if only_ask:
        return True
    if m["city"]:
        found = json.loads(_get("https://geocoding-api.open-meteo.com/v1/search?count=1&name="
                                + urllib.parse.quote(m["city"]))).get("results")
        if not found:
            return f"I couldn't find a place called {m['city'].title()}."
        place = {"name": found[0]["name"], "lat": found[0]["latitude"], "lon": found[0]["longitude"]}
    if not place:
        return "Which city? Ask for the weather in Pune, for example, or set your city in Settings."
    w = json.loads(_get("https://api.open-meteo.com/v1/forecast?current=temperature_2m,weather_code"
                        "&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max&forecast_days=2&timezone=auto"
                        f"&latitude={float(place['lat']):.2f}&longitude={float(place['lon']):.2f}"))
    day = w["daily"]
    span = lambda i: (f"{round(day['temperature_2m_min'][i])}° to {round(day['temperature_2m_max'][i])}°, "
                      f"with a {round(day['precipitation_probability_max'][i] or 0)}% chance of rain")
    if "tomorrow" in low:
        return f"Tomorrow in {place['name']}: {span(1)}."
    sky = next((name for code, name in SKY if w["current"]["weather_code"] <= code), "")
    return f"It's {round(w['current']['temperature_2m'])}° and {sky} in {place['name']}. Today: {span(0)}."


def _news(low: str, _place, only_ask=False):
    names = "|".join([*filter(None, FEEDS), *SUBJECTS])
    m = re.fullmatch(r"(?:(?:show|tell|give|read|get)(?: me)? |what's |what is |any )?(?:(?:the|some|latest|top|recent|breaking|today's) )*"
                     rf"(?:({names}) )?(?:news|headlines)(?: today)?(?: (?:about|on|from|in) (?:the )?({names}))?(?: today)?", low)
    if not m:
        return None
    if only_ask:
        return True
    subject = m[1] or m[2] or ""
    subject = SUBJECTS.get(subject, subject)
    titles = [" ".join((t.text or "").split()) for t in ET.fromstring(_get("https://feeds.bbci.co.uk/" + FEEDS[subject])).findall("./channel/item/title")]
    if not titles:
        raise ValueError
    about = {"": "Top news", "tech": "Technology news", "india": "News from India", "world": "World news"}.get(subject, f"{subject.capitalize()} news")
    return f"{about}, from BBC News:\n" + "\n".join(f"{i}. {t}" for i, t in enumerate(titles[:5], 1))


def _code(words: str) -> str:
    words = words.strip()
    return MONEY.get(words) or MONEY.get(words.removesuffix("s")) or (words.upper() if re.fullmatch("[a-z]{3}", words) else "")


def _money(low: str, _place, only_ask=False):
    m = re.fullmatch(r"(?:convert |how much is |how much are |what's |what is )?([$₹€£¥])?\s*([\d,]*\.?\d+)?\s*([a-z ]+?)?\s*(?: in| to| into|=)\s+([a-z ]+|[$₹€£¥])", low)
    if not m or not (m[1] or m[3]) or not m[2]:
        return None
    a, b = _code(m[1] or m[3]), _code(m[4])
    known = set(MONEY.values()) | set(_rates.get("of", {})) | {"SEK", "NOK", "DKK", "NZD", "HKD", "PLN", "PHP", "IDR", "ILS", "CZK", "HUF", "RON", "ISK"}
    if a not in known or b not in known:
        return None
    if only_ask:
        return True
    if _rates.get("day") != date.today():
        _rates.update(of={"EUR": 1.0} | json.loads(_get("https://api.frankfurter.dev/v1/latest?base=EUR"))["rates"], day=date.today())
    amount = float(m[2].replace(",", ""))
    return f"{amount:,.10g} {a} is about {amount / _rates['of'][a] * _rates['of'][b]:,.2f} {b}, at the European Central Bank's latest rate."


def _crypto(low: str, _place, only_ask=False):
    m = re.fullmatch(r"(?:(?:what's|what is|how much is|how much are)\s+)?"
                     r"(?:(?:the )?(?:current |today's )?(?:price|value|rate) of\s+)?"
                     r"(?:(?:1|one|a)\s+)?([a-z][a-z ]*?)(?:\s+(?:coin|price|value|rate|now|today))?"
                     r"(?:\s+(?:in|to)\s+([a-z]{3,7}))?", low)
    if not m:
        return None
    coin = COINS.get(m[1].strip())
    vs = (m[2] or "usd").strip()
    if not coin or vs not in VS:
        return None
    if only_ask:
        return True
    want = {"dollars": "usd", "rupees": "inr", "euros": "eur", "pounds": "gbp", "yen": "jpy"}.get(vs, vs)
    data = json.loads(_get(f"https://api.coingecko.com/api/v3/simple/price?ids={coin}&vs_currencies={want}", 5))
    price = data[coin][want]
    shown = f"{price:,.2f}" if price >= 1 else f"{price:.6g}"
    return f"1 {m[1].strip()} is about {VS[vs]}{shown} right now (CoinGecko)."


def _meaning(low: str, _place, only_ask=False):
    m = re.fullmatch(r"(?:what's |what is |tell me )?(?:the )?meaning of (?:the word )?([a-z-]{2,30})|define (?:the word )?([a-z-]{2,30})"
                     r"|what does (?:the word )?([a-z-]{2,30}) mean", low)
    word = m and (m[1] or m[2] or m[3])
    if not word or word in ("life", "this", "that", "it"):
        return None
    if only_ask:
        return True
    found = json.loads(_get("https://api.dictionaryapi.dev/api/v2/entries/en/" + word, 4))[0]["meanings"]
    lines = [f"{part['partOfSpeech']}: {part['definitions'][0]['definition']}" for part in found[:3]]
    return f"{word.capitalize()}\n" + "\n".join(lines)


# ---- needs nothing ----

def _chance(low: str) -> str:
    if re.fullmatch(r"(?:flip|toss)(?: me)? a coin|heads or tails|coin (?:flip|toss)", low):
        return random.choice(("Heads!", "Tails!"))
    if m := re.fullmatch(r"(?:roll|throw)(?: me)? (a|an|one|two|2|three|3)? ?(?:dice|die)", low):
        rolled = [random.randint(1, 6) for _ in range({"two": 2, "2": 2, "three": 3, "3": 3}.get(m[1], 1))]
        return f"You rolled {' and '.join(map(str, rolled))}." + (f" That's {sum(rolled)}." if len(rolled) > 1 else "")
    if m := re.fullmatch(r"(?:pick|choose|give me|say) a (?:random )?number (?:between|from) (\d{1,9}) (?:and|to) (\d{1,9})", low):
        a, b = sorted((int(m[1]), int(m[2])))
        return f"{random.randint(a, b)}!"
    if m := re.fullmatch(r"(?:pick|choose|decide)(?: for me)?(?: between)?:? (.{1,60}) or (.{1,60})", low):
        return f"I'd go with {random.choice([*re.split(r', ?', m[1]), m[2]]).strip()}."
    return ""


def _computer(low: str) -> str:
    asked = re.fullmatch(r"(?:(?:what's|what is|how's|how is|show me|check|how much|how full is) )?(?:my |the |is my |is the )?"
                         r"(battery|charge|storage|disk|space|memory|ram|computer|laptop|pc)(?: space)?"
                         r"(?: (?:level|percentage|status|usage|left|doing|is left|do i have|do i have left|is free|free|is used))*", low)
    if not asked:
        return ""
    now, what = stats.read(), asked[1]
    battery = f"The battery is at {now['battery']}%, {(now['battery_text'] or 'unknown').lower()}." if now["battery"] is not None else "This computer has no battery."
    storage, memory = f"{now['disk_text']} on the disk.", f"Memory: {now['memory_text']} used."
    return (battery if what in ("battery", "charge") else storage if what in ("storage", "disk", "space")
            else memory if what in ("memory", "ram") else f"{battery}\n{storage}\n{memory}")


def _days_until(low: str, today: date | None = None) -> str:
    m = re.fullmatch(r"how (?:many days|long) (?:until|till|to|before|is it (?:until|till)|are left (?:until|till))(?: the)? (.+)", low)
    if not m:
        return ""
    today, day = today or date.today(), DAYS.get(m[1])
    if not day and (d := re.fullmatch(r"(?:(\d{1,2})(?:st|nd|rd|th)?(?: of)? ([a-z]+)|([a-z]+) (\d{1,2})(?:st|nd|rd|th)?)", m[1])):
        month = next((i for i, name in enumerate(MONTHS, 1) if len(d[2] or d[3]) > 2 and name.startswith(d[2] or d[3])), 0)
        day = month and (month, int(d[1] or d[4]))
    if not day:
        return ""
    try:
        when = date(today.year, *day)
        when = when if when >= today else date(today.year + 1, *day)
    except ValueError:
        return ""
    left = (when - today).days
    return "That's today!" if not left else f"{left} {'day' if left == 1 else 'days'}, until {when:%A, %-d %B %Y}."
