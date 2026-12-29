"""Reminders, timers and alarms: understanding them, and keeping them on disk.

Plain rules, no AI, and nothing leaves this computer. Thread (thread.py) shows
them when they are due; both programs share one small file.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import secrets
import time
from datetime import datetime, timedelta
from pathlib import Path

FILE = Path.home() / ".local/share/jarvis/reminders.json"
MOST = 100
LONGEST = 366 * 86400


# ---- saving ---------------------------------------------------------------

def load() -> list[dict]:
    """Everything still to come or waiting for "Done", soonest first."""
    try:
        items = json.loads(FILE.read_text())
        return sorted((i for i in items if isinstance(i["due"], (int, float))
                       and isinstance(i["text"], str) and i["id"] and i["kind"]
                       and (not i.get("repeat") or next_time(i["repeat"], 0))),
                      key=lambda i: i["due"])
    except (OSError, ValueError, TypeError, KeyError, StopIteration):
        return []


def _change(edit) -> None:
    """Edit the list safely while the other program may be doing the same."""
    FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(FILE.with_suffix(".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        items = edit(load())
        new = FILE.with_suffix(".new")
        new.write_text(json.dumps(items))
        os.replace(new, FILE)


def next_time(repeat: dict, after: float) -> float:
    """repeat is {"days": [0 for Monday, ...], "hour": 8, "minute": 0}"""
    start = datetime.fromtimestamp(after).replace(
        hour=repeat["hour"], minute=repeat["minute"], second=0, microsecond=0)
    return next(due.timestamp() for n in range(9)
                if (due := start + timedelta(days=n)).weekday() in repeat["days"]
                and due.timestamp() > after)


def add(kind: str, text: str, due: float, repeat: dict | None = None) -> dict:
    item = {"id": secrets.token_hex(6), "kind": kind, "text": text, "due": due}
    if repeat:
        item["repeat"] = repeat
    _change(lambda items: [*items, item])
    return item


def remove(ids: set) -> None:
    _change(lambda items: [i for i in items if i["id"] not in ids])


def finish(key: str, now: float | None = None) -> None:
    """Done for this time: a repeating one waits for its next turn."""
    now = now or time.time()
    _change(lambda items: [i | {"due": next_time(i["repeat"], now)} if i["id"] == key else i
                           for i in items if i["id"] != key or i.get("repeat")])


def snooze(key: str, seconds: int = 300) -> None:
    _change(lambda items: [i | {"due": time.time() + seconds} if i["id"] == key else i
                           for i in items])


# ---- words for times ------------------------------------------------------

ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
        "fifteen sixteen seventeen eighteen nineteen").split()
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50}
WORDS = {w: n for n, w in enumerate(ONES)} | TENS
_word = "|".join(sorted(WORDS, key=len, reverse=True))
NUMBER = rf"(?:\d+(?:\.\d+)?|(?:{'|'.join(TENS)})[- ](?:{'|'.join(ONES[1:10])})|{_word}|an?)"
UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}
UNIT = r"(?:seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?)\b"
PIECE = (rf"(?:half an? (?:hour|minute)|(?:a )?quarter of an hour"
         rf"|{NUMBER}(?: and a half)?[- ]?{UNIT}(?: and a half)?)")
LENGTH = rf"{PIECE}(?:(?:,? and |, | ){PIECE})*"

HOUR = rf"(?:\d{{1,2}}|{'|'.join(sorted(ONES[1:13], key=len, reverse=True))})"
MINUTE = r"(?:\d\d|fifteen|thirty|forty[- ]five)"
DAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
MONTHS = ("january february march april may june july august september october "
          "november december").split()
_day = rf"(?:{'|'.join(DAYS)})"
_days = rf"{_day}s?(?:(?:,? and |, ?| & | ){_day}s?)*"
KINDS = {
    "repeat": rf"(?:every|each)(?: single)? (?:(?P<unit>day|weekday|weekend|week|morning|afternoon|evening|night)"
              rf"|(?P<on>{_days}))(?: except(?: on)? (?P<but>{_days}|weekends))?"
              rf"|(?P<unit2>daily|weekly)|on (?P<unit3>weekday|weekend)s"
              rf"|(?:on )?(?P<on2>{_day}s(?:(?:,? and |, ?| & ){_day}s)*)",
    "length": rf"(?:in|after) (?P<length>{LENGTH})(?: from now)?|(?P<length2>{LENGTH}) from now",
    "clock": rf"(?:(?:at|by|around) )?(?:(?P<h>{HOUR})(?:[:. ](?P<m>{MINUTE}))?"
             rf"(?: ?(?P<ap>[ap])\.? ?m\b\.?| ?o.?clock)|(?P<h2>\d{{1,2}}):(?P<m2>\d\d)"
             rf"|(?P<named>noon|midday|midnight)|(?P<part>half|quarter) (?P<way>past|to) (?P<h4>{HOUR}))"
             rf"|(?:at|by) (?P<h3>{HOUR})(?:[: ](?P<m3>{MINUTE}))?",
    "day": rf"(?:(?P<near>today|tomorrow|(?:the )?day after tomorrow)|(?:on |this |next )*(?P<week>{'|'.join(DAYS)})"
           rf"|(?:on )?(?P<month>{'|'.join(MONTHS)}) (?:the )?(?P<date>\d{{1,2}})(?:st|nd|rd|th)?"
           rf"|(?:on )?(?:the )?(?P<date2>\d{{1,2}})(?:st|nd|rd|th)? (?:of )?(?P<month2>{'|'.join(MONTHS)}))"
           r"(?: (?P<dp>morning|afternoon|evening|night))?",
    "time_of_day": r"(?P<tonight>tonight|at night)|(?:in the|this) (?P<tod>morning|afternoon|evening)",
}
USUAL = {"morning": 9, "afternoon": 15, "evening": 18, "night": 20}


TIME = rf"(?:{HOUR}(?:[: ]{MINUTE})?(?: ?[ap]\.? ?m\b\.?| ?o.?clock)?|noon|midnight)"
SEVERAL = rf"\b(?:at )?({TIME}(?:(?:,? and |, )(?:at )?{TIME})+)(?=$|[ ,])"


class Unclear(Exception):
    """The time was understood but can't be used; the message says why."""


def _number(word: str) -> float:
    word = word.lower().replace("-", " ")
    if word in ("a", "an"):
        return 1
    return sum(WORDS[w] for w in word.split()) if word.split()[0] in WORDS else float(word)


def seconds(words: str) -> int:
    """"an hour and a half" -> 5400"""
    total = 0.0
    for m in re.finditer(PIECE, words, re.I):
        piece = m[0].lower()
        if piece.startswith("half"):
            total += 1800 if "hour" in piece else 30
        elif "quarter of" in piece:
            total += 900
        else:
            n = re.match(NUMBER, piece)[0]
            unit = UNITS[re.search(UNIT, piece[len(n):].replace(" and a half", ""))[0][0]]
            total += (_number(n) + (0.5 if "and a half" in piece else 0)) * unit
    if not 0 < total <= LONGEST:
        raise Unclear("Choose a time between one second and one year.")
    return max(1, round(total))


def _take(text: str) -> tuple[dict, str]:
    """Lift time words off the start and end of a request, leaving the rest."""
    found: dict = {}
    more = True
    while more and "length" not in found:
        more = False
        for kind, rule in KINDS.items():
            if kind in found or (kind == "length" and found):
                continue
            m = (re.match(rf"(?:{rule})(?=$|[ ,])[ ,]*", text, re.I)
                 or re.search(rf"(?:^|[ ,]+)(?:{rule})$", text, re.I))
            if m:
                found[kind] = {k: v.lower() for k, v in m.groupdict().items() if v}
                text = (text[:m.start()] + text[m.end():]).strip(" ,")
                more = True
                break
    if "repeat" not in found:         # "take medicine every day with food"
        if m := re.search(rf"(?:^|[ ,]+)(?=every|each)(?:{KINDS['repeat']})(?=$|[ ,])", text, re.I):
            found["repeat"] = {k: v.lower() for k, v in m.groupdict().items() if v}
            text = (text[:m.start()] + text[m.end():]).strip(" ,")
    if not found.keys() - {"repeat"}:  # "call Sam at 5 about the party"
        for kind, rule in list(KINDS.items())[1:]:
            if m := re.search(rf"(?<=[ ,])(?:{rule})(?=[ ,])", text, re.I):
                found[kind] = {k: v.lower() for k, v in m.groupdict().items() if v}
                text = text[:m.start()].rstrip(" ,") + " " + text[m.end():].lstrip(" ,")
                break
    return found, text


def _repeat_days(found: dict) -> list[int]:
    said = found["repeat"]
    unit = said.get("unit") or said.get("unit2") or said.get("unit3") or ""
    named = lambda words: {DAYS.index(d) for d in re.findall(_day, words)}
    if unit in ("week", "weekly"):
        if "week" not in found.get("day", {}):
            raise Unclear("Which day of the week? For example, every Monday at 9.")
        return [DAYS.index(found["day"]["week"])]
    if "day" in found:
        raise Unclear("I can repeat something daily or on certain weekdays, "
                      "but not with a start or end date.")
    days = (named(said.get("on") or said.get("on2") or "")
            or {"weekday": set(range(5)), "weekend": {5, 6}}.get(unit, set(range(7))))
    but = said.get("but", "")
    days -= {5, 6} if but == "weekends" else named(but)
    if not days:
        raise Unclear("That leaves no days to remind you on.")
    return sorted(days)


def _repeat_time(found: dict, morning: bool) -> dict | None:
    """The time of day for a repeating reminder, or None when it wasn't said."""
    tod = found["repeat"].get("unit", "")
    found = {k: v for k, v in found.items() if k not in ("repeat", "day")}
    if tod in USUAL:
        found["time_of_day"] = {"tonight": "x"} if tod == "night" else {"tod": tod}
    if not found:
        return None
    # Worked out as if for tomorrow, so "at 8" doesn't depend on the time now.
    when = _due(found | {"day": {"near": "tomorrow"}}, datetime.now(), morning)
    return {"hour": when.hour, "minute": when.minute}


def _due(found: dict, now: datetime, morning=False) -> datetime:
    if "length" in found:
        return now + timedelta(seconds=seconds(next(iter(found["length"].values()))))
    clock, day = found.get("clock", {}), found.get("day", {})
    tod = found.get("time_of_day", {})
    tod = "night" if "tonight" in tod else tod.get("tod") or day.get("dp")

    base = now.replace(hour=0, minute=0, second=0, microsecond=0)
    near = day.get("near", "")
    if near:
        base += timedelta(days=2 if "after" in near else near == "tomorrow")
    elif "week" in day:
        base += timedelta(days=(DAYS.index(day["week"]) - now.weekday()) % 7)
    elif day:
        month = MONTHS.index(day.get("month") or day["month2"]) + 1
        try:
            base = base.replace(month=month, day=int(day.get("date") or day["date2"]))
            if base.date() < now.date():
                base = base.replace(year=base.year + 1)
        except ValueError as e:
            raise Unclear("That date doesn't exist.") from e

    fixed, minute = True, 0           # fixed: morning or afternoon is certain
    if not clock:
        hour = USUAL[tod or "morning"]
    elif "named" in clock:
        hour = 12
        if clock["named"] == "midnight":
            hour, base = 0, base + timedelta(days=1)
    else:
        hour = int(_number(clock.get("h") or clock.get("h2") or clock.get("h3") or clock["h4"]))
        said = clock.get("m") or clock.get("m2") or clock.get("m3")
        minute = int(_number(said)) if said else 0
        if "part" in clock:
            minute = 30 if clock["part"] == "half" else 15
            if clock["way"] == "to":
                hour, minute = (hour - 1) or 12, 60 - minute
        written = clock.get("h2", "")
        if hour > 23 or minute > 59 or ("ap" in clock and not 1 <= hour <= 12):
            raise Unclear("That time doesn't exist.")
        if "ap" in clock:
            hour = hour % 12 + (12 if clock["ap"] == "p" else 0)
        elif hour > 12 or hour == 0 or written.startswith("0"):
            pass                      # 24-hour clock
        elif tod == "night" and (hour < 5 or hour == 12):
            hour, base = hour % 12, base + timedelta(days=1)
        elif tod:
            hour = hour % 12 + (0 if tod == "morning" else 12)
        elif morning and 4 <= hour < 12:
            pass                      # nobody asks to be woken at 7 in the evening
        elif day and near != "today":
            hour = hour + 12 if hour < 7 else hour
        else:
            fixed = False             # "at 5": whichever 5 comes next
    due = base + timedelta(hours=hour, minutes=minute)
    if not fixed:
        choices = [due.replace(hour=hour % 12), due.replace(hour=hour % 12 + 12)]
        due = next((c for c in choices if c > now), choices[0] + timedelta(days=1))
    if due <= now:
        if near == "today":
            raise Unclear(f"{_hour(due)} has already passed today.")
        due += timedelta(days=7 if "week" in day else 1)
    return due


# ---- words for the person -------------------------------------------------

def _hour(when: datetime) -> str:
    return when.strftime("%I:%M %p").lstrip("0")


def when_text(due: float, now: float | None = None) -> str:
    when, today = datetime.fromtimestamp(due), datetime.fromtimestamp(now or time.time())
    days = (when.date() - today.date()).days
    day = ("" if days == 0 else "tomorrow " if days == 1 else when.strftime("on %A ")
           if 0 < days < 7 else f"on {when.day} {when.strftime('%B')} ")
    return f"{day}at {_hour(when)}"


def repeat_text(days: list[int]) -> str:
    if len(days) == 7:
        return "every day"
    if days in ([0, 1, 2, 3, 4], [5, 6]):
        return "every weekday" if len(days) == 5 else "every weekend"
    if len(days) == 6:
        return "every day except " + DAYS[({*range(7)} - {*days}).pop()].capitalize()
    names = [DAYS[d].capitalize() for d in days]
    return "every " + " and ".join(x for x in (", ".join(names[:-1]), names[-1]) if x)


def row_text(item: dict, now: float) -> str:
    """Short, for Thread's list: "Mon and Thu, 7:00 PM"."""
    if item["kind"] == "timer":
        return left_text(item["due"], now)
    when, repeat = datetime.fromtimestamp(item["due"]), item.get("repeat")
    if not repeat or (when.hour, when.minute) != (repeat["hour"], repeat["minute"]):
        return when_text(item["due"], now).removeprefix("at ")       # once, or snoozed
    days = repeat_text(repeat["days"]).removeprefix("every ")
    for name in DAYS:
        days = days.replace(name.capitalize(), name[:3].capitalize())
    days = {"day": "Every day", "weekday": "Weekdays", "weekend": "Weekends"}.get(days, days)
    return f"{days.replace('day except', 'Except')}, {_hour(when)}"


def length_text(total: float) -> str:
    total = max(0, round(total))
    parts = []
    for size, name in ((86400, "day"), (3600, "hour"), (60, "minute"), (1, "second")):
        n, total = divmod(total, size)
        if n:
            parts.append(f"{n} {name}{'s' * (n > 1)}")
    return " and ".join(parts[:2]) or "no time"


def left_text(due: float, now: float) -> str:
    """A countdown: 4:09 or 1:04:09."""
    total = max(0, round(due - now))
    hours, rest = divmod(total, 3600)
    return (f"{hours}:{rest // 60:02d}" if hours else str(rest // 60)) + f":{rest % 60:02d}"


def _describe(item: dict, now: float) -> str:
    if item["due"] <= now:
        return f"{item['text']}, due now"
    if item["kind"] == "timer":
        return f"{item['text']}, {length_text(item['due'] - now)} left"
    if item.get("repeat"):
        return (f"{item['text']} {repeat_text(item['repeat']['days'])}, "
                f"next {when_text(item['due'], now)}")
    return f"{item['text']} {when_text(item['due'], now)}"


# ---- requests -------------------------------------------------------------

_waiting: dict = {}        # a request that still needs its time

MAKE = r"(?:(?:set|start|create|make|add|put|begin)(?: me)?(?: up)? )?"
TIMER = (rf"{MAKE}(?:(?:a |an |another |the )?(?P<a>{LENGTH})[- ]timer"
         rf"|(?:a |another |the |my )?timer (?:for |of )?(?P<b>{LENGTH}))"
         r"(?: (?:for|to|called|named) (?P<name>.+))?")
SHOW = (r"(?!what(?:'s| is) an? )(?:what(?:'s| is| are)|show|list|read|tell me|do i have)(?: me)?(?: (?:any|all|all of))?"
        r"(?: my| the)?(?: \w+)? (?P<what>reminder|timer|alarm)s?(?: (?:do i have|are there|set|left).*)?")
LEFT = r"how (?:long|much time|much longer)(?: is| do i have)?(?: left| remaining)(?: (?:on|for|in) (?:my|the) timer)?"
STOP = (r"(?:cancel|stop|delete|remove|clear|turn off|dismiss) (?P<all>all )?(?:of )?(?:my |the |that |this )?"
        r"(?:(?P<which>.+) )?(?P<what>reminder|timer|alarm)(?P<many>s?)(?: (?:to|about|for|called) (?P<name>.+))?")


def _set(kind: str, text: str, due: float, now: float, repeat: dict | None = None) -> dict:
    if len(load()) >= MOST:
        return {"say": "You have too many reminders. Cancel some first."}
    add(kind, text, due, repeat)
    if repeat:
        hour = _hour(datetime.fromtimestamp(due))
        first = when_text(due, now).split("at ")[0].strip() or "today"
        said = f"{repeat_text(repeat['days'])} at {hour}, starting {first.removeprefix('on ')}"
        return {"say": f"Alarm set {said}." if kind == "alarm"
                else f"I'll remind you {said}: {text}.", "set": True}
    if kind == "timer":
        return {"say": f"Timer set for {length_text(due - now)}.", "set": True}
    if kind == "alarm":
        return {"say": f"Alarm set {when_text(due, now)}.", "set": True}
    return {"say": f"I'll remind you {when_text(due, now)}: {text}.", "set": True}


def _schedule(kind: str, text: str, found: dict, now: float) -> dict:
    alarm = kind == "alarm"
    if "repeat" not in found:
        return _set(kind, text, _due(found, datetime.fromtimestamp(now), alarm).timestamp(), now)
    if "length" in found:
        raise Unclear("I can repeat something daily or on certain weekdays, at a set time.")
    days, at = _repeat_days(found), _repeat_time(found, alarm)
    if not at:
        return _later(kind, text, "At what time?", now, found)
    repeat = {"days": days} | at
    return _set(kind, text, next_time(repeat, now), now, repeat)


def _later(kind: str, text: str, question: str, now: float, found: dict | None = None) -> dict:
    _waiting.clear()
    _waiting.update(kind=kind, text=text, until=now + 180, found=found or {})
    return {"say": question}


def understand(text: str, now: float | None = None) -> dict | None:
    """Handle a reminder request, or None when it is about something else.
    "set" in the answer means Thread has something to wait for."""
    now = now or time.time()
    try:
        return _understand(text.strip(" .!?,"), now)
    except Unclear as e:
        return {"say": str(e)}


def _understand(text: str, now: float) -> dict | None:
    asked = dict(_waiting) if _waiting.get("until", 0) > now else {}
    _waiting.clear()
    if asked:                          # the answer to "When?"
        if re.fullmatch(r"(cancel|never ?mind|no|stop|forget it)", text, re.I):
            return {"say": "Okay, nothing was set."}
        if not asked["found"] and (m := re.fullmatch(rf"(?:for |in )?({LENGTH})", text, re.I)):
            return _set(asked["kind"], asked["text"], now + seconds(m[1]), now)
        if asked["kind"] != "timer":
            found, rest = _take("at " + text if re.fullmatch(HOUR, text, re.I) else text)
            if found and not rest:
                return _schedule(asked["kind"], asked["text"], asked["found"] | found, now)

    if m := re.fullmatch(TIMER, text, re.I):
        name = m["name"] or "Timer"
        return _set("timer", name[0].upper() + name[1:], now + seconds(m["a"] or m["b"]), now)
    if re.fullmatch(MAKE[:-1] + r"(?:a |another |the |my )?timer", text, re.I):
        return _later("timer", "Timer", "For how long?", now)
    if m := re.fullmatch(SHOW, text, re.I) or re.fullmatch(LEFT, text, re.I):
        return _show(m.groupdict().get("what") or "timer", now)
    if m := re.fullmatch(STOP, text, re.I):
        return _cancel(m, now)

    # "a daily reminder at 8" is the same as "a reminder at 8 every day"
    if m := re.fullmatch(rf"({MAKE})(?:an? |my )?(daily|weekday|weekend) ((?:alarm|reminder)\b.*)", text, re.I):
        text = f"{m[1]}{m[3]} every {'day' if m[2].lower() == 'daily' else m[2]}"
    kind = "reminder"
    if m := re.fullmatch(MAKE + r"(?:an |the |another |my )?alarm(?: (?:for|at) (?P<rest>.+)| (?P<rest2>.+))?",
                         text, re.I):
        rest, kind = m["rest"] or m["rest2"] or "", "alarm"
        if m["rest"] and re.match(rf"{HOUR}(?=$|[ :])", rest, re.I):
            rest = "at " + rest
    elif m := re.fullmatch(r"wake me(?: up)?(?: (?P<rest>.+))?", text, re.I):
        rest, kind = m["rest"] or "", "alarm"
    elif m := re.fullmatch(MAKE + r"(?:a |an |another )?reminder(?: (?:for|on))?(?: (?P<rest>.+))?", text, re.I):
        rest = m["rest"] or ""
    elif m := re.fullmatch(r"remind me(?: (?P<rest>.+))?", text, re.I):
        rest = m["rest"] or ""
        # "remind me what a noun is" is a question for the chat.
        if re.match(r"(?:again )?(what|how|why|who|whose|where|when|which|if|again)\b", rest, re.I):
            return None
    else:
        return None

    if re.search(rf"\b(?:every|each) (?:other|few|{NUMBER}|{UNIT}(?<!day)(?<!week)|month|year)\b"
                 r"|\b(?:hourly|monthly|yearly|fortnightly)$", rest, re.I):
        raise Unclear("I can repeat something daily or on certain weekdays, but not that way yet.")
    if re.search(r"\b(?:once|twice|thrice|times) (?:a|per|each|every) (?:day|week)\b", rest, re.I):
        raise Unclear("Tell me the times, for example every day at 8 am and 8 pm.")
    # "at 8 am and 8 pm": one reminder for each time.
    several = re.search(SEVERAL, rest, re.I)
    if several and (several[0].lower().startswith("at ") or re.search(r"\d ?[ap]\.? ?m\b", several[0], re.I)):
        times = re.findall(TIME, several[1], re.I)
        half = re.search(r"[ap]\.? ?m\b", times[-1], re.I)
        if len(times) > 6:
            raise Unclear("That's a lot of times. Try up to six at once.")
        hour = lambda t: _number(re.match(rf"{HOUR}", t, re.I)[0])
        plain = lambda t: re.fullmatch(rf"{HOUR}(?:[: ]{MINUTE})?", t, re.I) and hour(t) <= 12
        if half:
            # "at 8 and 10 pm" is evening for both; "at 8 and 2 pm" is not.
            other = "am" if half[0][0].lower() == "p" else "pm"
            times = [t if not plain(t) else f"{t} {half[0] if hour(t) % 12 <= hour(times[-1]) % 12 else other}"
                     for t in times]
        elif kind == "reminder" and all(map(plain, times)) and "morning" not in rest.lower() \
                and 1 <= hour(times[0]) < 7 and hour(times[0]) < hour(times[-1]):
            times = [f"{t} pm" for t in times]       # "at 5 and 7"
        asks = [f"{rest[:several.start()]}at {t}{rest[several.end():]}" for t in times]
        before = {i["id"] for i in load()}
        try:
            said = [_understand_one(kind, ask, now) for ask in asks]
        except Unclear:                  # all of them, or none
            remove({i["id"] for i in load()} - before)
            raise
        return {"say": "\n".join(d["say"] for d in said), "set": any(d.get("set") for d in said)}
    return _understand_one(kind, rest, now)


def _understand_one(kind: str, rest: str, now: float) -> dict:
    found, rest = _take(rest)
    if "repeat" in found and re.search(r"(?:^| )(?:starting|from|until|till|and)(?: on)?$"
                                       rf"|\bat {HOUR}\b", rest, re.I):
        raise Unclear("I can repeat something daily or on certain weekdays at one time. "
                      "Ask once for each time, without a start or end date.")
    rest = re.sub(r"^(?:to|that|about|of|for)\s+", "", rest, flags=re.I).strip(" ,")
    words = rest[:1].upper() + rest[1:] or {"alarm": "Alarm"}.get(kind, "Reminder")
    if not found:
        return _later(kind, words, "When should I remind you?" if kind == "reminder"
                      else "For what time?", now)
    return _schedule(kind, words, found, now)


def _show(what: str, now: float) -> dict:
    items = load()
    if what == "timer":
        items = [i for i in items if i["kind"] == "timer"]
    elif what == "alarm":
        items = [i for i in items if i["kind"] == "alarm"]
    if not items:
        return {"say": f"You have no {what}s set."}
    return {"say": "\n".join(_describe(i, now) + "." for i in items[:12])}


def _cancel(m, now: float) -> dict:
    what, name = m["what"].lower(), (m["name"] or m["which"] or "").lower()
    items = [i for i in load() if i["kind"] == what]
    if not items and what == "reminder":
        items = load()
    if name and name not in ("last", "next", "current"):
        items = [i for i in items if name in i["text"].lower()]
    elif not m["all"] and not m["many"]:
        items = [i for i in items if i["due"] <= now] or items     # the one ringing
    if not items:
        return {"say": f"I couldn't find that {what}."}
    if len(items) > 1 and not m["all"] and not m["many"]:
        return {"say": f"You have {len(items)}. Tell me which one, or cancel it in Thread:\n"
                       + "\n".join(_describe(i, now) + "." for i in items[:12])}
    # Stopping one that rings only ends it for now; cancelling ends the series.
    if len(items) == 1 and items[0].get("repeat") and items[0]["due"] <= now \
            and re.match(r"stop|turn off|dismiss", m[0], re.I):
        finish(items[0]["id"], now)
        due = next(i["due"] for i in load() if i["id"] == items[0]["id"])
        return {"say": f"Stopped. The next one is {when_text(due, now)}."}
    remove({i["id"] for i in items})
    if len(items) == 1 and items[0].get("repeat"):
        return {"say": f"Cancelled {items[0]['text']}. It won't repeat any more."}
    return {"say": f"Cancelled {items[0]['text']}." if len(items) == 1
            else f"Cancelled {len(items)} {what}s."}
