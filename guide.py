"""Hika shows how things are done: he walks over, points his stick, moves the
cursor and explains each step.

Lessons are written here, by hand. Nothing the AI says can move the cursor. The
desktop asks the person before every lesson, and the last button of a lesson is
pointed at but left for the person to press, unless they asked for it.
"""
from __future__ import annotations

import math
import re
import secrets
import threading
import time
from collections import OrderedDict

import hands
import screen
import windows

SYSTEM = ("System", "shell", "Open the menu at the top right corner.")
GEAR = ("Settings", "shell", "Press the gear to open Settings.")


def quick(name: str, words: str) -> list[tuple]:
    return [SYSTEM, (name, "shell", words)]


def page(name: str, words: str) -> list[tuple]:
    return [SYSTEM, GEAR, (name, "gnome-control-center", words)]


# What people call it, then the steps: (button, where it is, what Hika says).
LESSONS = [
    (r"wi-?fi|internet|wireless", quick("Wi-Fi", "This turns Wi-Fi on or off. The arrow beside it lists the networks.")),
    (r"bluetooth", quick("Bluetooth", "This turns Bluetooth on or off. The arrow beside it lists your devices.")),
    (r"night light|blue light", quick("Night Light", "Night Light makes the screen warmer, which is easier on your eyes.")),
    (r"dark (?:mode|style|theme)|light (?:mode|theme)", quick("Dark Style", "Dark Style switches your apps between light and dark.")),
    (r"airplane mode|aeroplane mode|flight mode", quick("Airplane Mode", "Airplane Mode turns off every wireless connection.")),
    (r"power mode|battery saver|power saver", quick("Power Mode", "Power Mode chooses between saving battery and more speed.")),
    (r"screenshot|screen recording|record (?:my |the )?screen", quick("Take Screenshot", "This takes a picture or a video of your screen.")),
    (r"lock (?:my |the )?(?:screen|computer|laptop|pc)", quick("Lock Screen", "This locks the screen. You need your password to come back.")),
    (r"(?:shut ?down|power off|turn off|switch off|restart|reboot|log ?out|sign out)(?: (?:my |the )?(?:computer|laptop|pc))?$",
     quick("Power Off Menu", "This opens Suspend, Restart, Power Off and Log Out. I leave it to you.")),
    (r"wallpaper|background|accent colou?r|appearance", page("Appearance", "Appearance has the wallpaper, the colours, and light or dark.")),
    (r"resolution|displays?|second (?:screen|monitor)|monitor|refresh rate|text size|scal(?:e|ing)", page("Displays", "Displays has the resolution and the size of everything.")),
    (r"sound (?:settings?|output|input)|speakers?|headphones?|microphone|volume levels?", page("Sound", "Sound is where you pick speakers and microphones.")),
    (r"notifications?|do not disturb", page("Notifications", "Notifications lets you choose which apps may interrupt you.")),
    (r"keyboard|shortcuts?|input languages?|typing language", page("Keyboard", "Keyboard has your languages and the shortcuts.")),
    (r"mouse|touchpad|pointer speed|scroll direction", page("Mouse & Touchpad", "Mouse and Touchpad has the pointer speed and scrolling.")),
    (r"battery|screen (?:timeout|blank)|sleep time|auto(?:matic)? suspend", page("Power", "Power has the battery, and when the screen turns off.")),
    (r"printers?", page("Printers", "Printers is where you add one.")),
    (r"dock|desktop icons", page("Ubuntu Desktop", "Ubuntu Desktop has the dock and the desktop icons.")),
    (r"default (?:apps?|browser)|app permissions?|uninstall apps?", page("Apps", "Apps has the default apps, and what each app may use.")),
    (r"accessibility|screen reader|zoom|bigger cursor|large text", page("Accessibility", "Accessibility has larger text, zoom and the screen reader.")),
    (r"privacy|location services", page("Privacy & Security", "Privacy and Security has the camera, microphone and location.")),
    (r"settings", [SYSTEM, ("Settings", "shell", "The gear opens Settings.")]),
    (r"(?:all (?:my |the )?)?apps|app(?:lications?)? (?:list|menu)|find (?:an )?app", [("Show Apps", "shell", "This shows every app you have.")]),
]
# Buttons that can't be taken back, or that agree to something, need a yes.
CAREFUL = re.compile(r"\b(delete|remove|erase|format|uninstall|buy|pay|order|purchase|transfer|send|post|publish|"
                     r"submit|confirm|accept|agree|allow|approve|grant|install|reset|empty|discard|power off|shut ?down|"
                     r"restart|log ?out|sign out|ok|yes)\b", re.I)
SWITCHES = {"Wi-Fi", "Bluetooth", "Night Light", "Dark Style", "Airplane Mode"}


class Stopped(Exception):
    """The person ended it."""


def lesson(text: str) -> dict | None:
    """{"title", "steps", "press", "on"} for a request, or None when it isn't one."""
    text = text.strip(" .?!")
    if m := re.fullmatch(r"(click|(?:press|tap|push)(?= (?:on|the|my)\b|.* (?:button|icon)$)|point (?:at|to)|hover over|"
                         r"show me where)(?: on)?(?: the| my)? (.+?)(?: (?:is|are))?", text, re.I):
        verb, name = m[1].lower(), re.sub(r"\s+(button|icon|is|are)$", "", m[2])
        if len(name.split()) > 5 or (verb == "show me where" and _find(name)):
            return _made(_find(name), name, False) if len(name.split()) <= 5 else None
        press = verb in ("click", "press", "tap", "push")
        return {"title": name, "steps": [(name, "", f"{'Press' if press else 'Here is'} {name}.")],
                "press": press, "on": None}
    if m := re.fullmatch(r"(?:control|use|take over|take control of) (?:my |the )?(?:screen|cursor|mouse|computer|laptop|pc)"
                         r"(?: and| to|,)* (.+)", text, re.I):
        steps, on = _find(m[1]), None
        if re.search(r"\b(turn|switch) on\b|\b(enable|start)\b", m[1], re.I):
            on = True
        elif re.search(r"\b(turn|switch) off\b|\b(disable|stop)\b", m[1], re.I):
            on = False
        # Without on or off a switch is only shown, never flipped blindly.
        return _made(steps, m[1], bool(steps) and (on is not None or steps[-1][0] not in SWITCHES), on)
    if m := re.fullmatch(r"(?:please )?(?:(?:show|teach|guide|help|tell) me (?:how (?:to|do i|i can)|to|through|with)|"
                         r"how (?:do|can|would) i|how to|where (?:is|are|do i find|can i find)) (.+)", text, re.I):
        # "notifications on Instagram" and "shortcuts in Blender" are not about this computer.
        elsewhere = re.search(r"\b(?:in|on|for|from|with) (?!(?:my |the |this )?(?:computer|laptop|pc|ubuntu|linux|screen|"
                              r"settings)\b)(\w+(?: \w+)?)$", m[1], re.I)
        if len(m[1].split()) <= 9 and not (elsewhere and not _find(elsewhere[1])):
            return _made(_find(m[1]), m[1], False)
    return None


def _find(words: str) -> list[tuple]:
    return next((steps for pattern, steps in LESSONS if re.search(rf"\b(?:{pattern})(?!\w)", words, re.I)), [])


def _made(steps, title, press, on=None) -> dict | None:
    if not steps:
        return None
    # Never press the power button, whatever was asked.
    return {"title": title, "steps": steps, "on": on,
            "press": press and steps[-1][0] != "Power Off Menu"}


def careful(plan: dict) -> bool:
    return bool(plan["press"] and CAREFUL.search(plan["steps"][-1][0]))


# ---- prepared lessons, started by the page --------------------------------
_plans: OrderedDict[str, dict] = OrderedDict()


def prepare(plan: dict) -> str:
    key = secrets.token_urlsafe(12)
    _plans[key] = plan
    while len(_plans) > 20:
        _plans.popitem(last=False)
    return key


class Hands(windows.Keys):
    """The pointer, and the keyboard for making a window full size."""

    DEVICES = 3

    def do(self, step: tuple) -> None:
        if step[0] == "wheel":
            self._notify("NotifyPointerAxisDiscrete", "ui", 0, step[1])
        else:
            super().do(step)


class Guide:
    WAIT = 14          # seconds for a button to show up after a click

    def __init__(self):
        self._lock, self._stop = threading.Lock(), threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def run(self, key, tell_page, tell_hika, speak, make_hands=Hands, make_screen=screen.Screen) -> None:
        plan = _plans.pop(key, None) if isinstance(key, str) else None
        if not plan:
            raise hands.HandError("That lesson has expired. Ask me again.")
        if not self._lock.acquire(blocking=False):
            raise hands.HandError("I'm already showing you something.")
        self._stop.clear()
        eyes = pointer = None
        try:
            eyes = make_screen()
            pointer = make_hands()
            began = time.monotonic()

            def waiting():
                tell_page(asking=True)         # fails when the page has gone, which ends it
                if self._stop.is_set():
                    raise Stopped
                if time.monotonic() - began > windows.ANSWER_WITHIN:
                    raise hands.HandError("Nobody answered the permission window, so I left the cursor alone.")
                time.sleep(0.2)
            pointer.prepare(waiting)
            pointer.start(waiting)
            self._show(plan, eyes, pointer, tell_page, tell_hika, speak)
        except Stopped:
            tell_page(step="Okay, I stopped.")
        finally:
            tell_hika(guide=None)
            if pointer:
                pointer.close()
            if eyes:
                eyes.close()
            self._lock.release()

    def _rest(self, seconds: float, tell_page) -> None:
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            if self._stop.wait(min(left, 0.25)):
                raise Stopped
            tell_page(busy=True)

    def _show(self, plan, eyes, pointer, tell_page, tell_hika, speak) -> None:
        wide, tall = eyes.size()
        # Nobody may ask where the pointer is, so it starts from a known place: the
        # bottom right corner, which has no hot corner on it.
        self._rest(0.7, tell_page)             # the permission window goes away
        pointer.do(("move", 6000, 6000))
        at = [wide - 1, tall - 1]
        steps = plan["steps"]
        for i, (name, where, words) in enumerate(steps):
            last = i == len(steps) - 1
            found = self._locate(name, where, eyes, pointer, tell_page, at)
            already = plan["on"] is not None and last and found.get("checked") == plan["on"]
            if already:
                words = f"{name} is already {'on' if plan['on'] else 'off'}."
            to = found["x"] + found["width"] / 2, found["y"] + found["height"] / 2
            # The desktop's own menus cover every window, him too, so he stands beside them.
            menu = found.get("menu") if where == "shell" else None
            tell_hika(guide={"to": to, "at": at, "menu": menu})
            tell_page(step=words)
            talk = threading.Thread(target=speak, args=(words,), daemon=True)
            talk.start()
            self._rest(0.5, tell_page)         # he sets off first
            self._glide(at, to, pointer, tell_page, tell_hika, menu)
            while talk.is_alive():             # finish the sentence before the click
                self._rest(0.2, tell_page)
            if (not last or plan["press"]) and not already:
                self._rest(0.35, tell_page)
                self._check(pointer)
                pointer.do(("button", True))
                time.sleep(0.07)
                pointer.do(("button", False))
                self._rest(0.8, tell_page)
            elif last:
                self._rest(3.5, tell_page)

    def _check(self, pointer) -> None:
        if self._stop.is_set():
            raise Stopped
        if pointer.closed:
            raise hands.HandError("Pointer control was ended, so I stopped there.")

    def _locate(self, name, where, eyes, pointer, tell_page, at) -> dict:
        if not where:
            found = eyes.find(name, "shell")
            if "x" in found:
                return found
            self._check(pointer)
            pointer.tap(0xFF09, held=0xFFE9)   # Alt+Tab: from Hika to the window used before
            self._rest(0.9, tell_page)
        end, pressed, tries = time.monotonic() + self.WAIT, 0.0, 0
        while True:
            found = eyes.find(name, where)
            if "x" in found:
                return found
            if found.get("missing") == "gone":
                raise hands.HandError("I lost sight of the screen, so I stopped.")
            if found.get("missing") == "not full size":
                # Only a full-size window has a known place. A window that is still opening
                # can miss the keys, so they are pressed again.
                if tries < 4 and time.monotonic() - pressed > 1.5:
                    self._check(pointer)
                    pointer.tap(0xFF52, held=windows.SUPER)
                    pressed, tries = time.monotonic(), tries + 1
                    end = max(end, pressed + 4)
                elif time.monotonic() > end:
                    raise hands.HandError(f"I can see {name}, but I can't tell where that window is. "
                                          "Make it full size and ask me again.")
            elif found.get("missing") == "off screen" and time.monotonic() < end:
                self._check(pointer)
                pointer.do(("move", found["at"][0] - at[0], found["at"][1] - at[1]))
                at[:] = found["at"]
                pointer.do(("wheel", 3 if found["down"] else -3))
            elif time.monotonic() > end:
                raise hands.HandError(f"I can't find {name} on the screen, so I stopped there.")
            self._rest(0.5, tell_page)

    def _glide(self, at, to, pointer, tell_page, tell_hika, menu) -> None:
        (x0, y0), start = at, time.monotonic()
        far = math.dist(at, to)
        lasts, told = min(1.9, max(0.5, far / 650)), 0.0
        while True:
            self._check(pointer)
            now = time.monotonic()
            part = min(1.0, (now - start) / lasts)
            ease = part * part * (3 - 2 * part)
            x, y = x0 + (to[0] - x0) * ease, y0 + (to[1] - y0) * ease
            pointer.do(("move", x - at[0], y - at[1]))
            at[:] = [x, y]
            if now - told > 0.05 or part >= 1:
                told = now
                tell_hika(guide={"to": to, "at": at, "menu": menu})
                tell_page(busy=True)
            if part >= 1:
                return
            time.sleep(0.012)


guide = Guide()
