"""Put two apps side by side.

Wayland lets no app move another's windows, so this presses the same keys a
person would: Super, the app's name, Enter, then Super and an arrow. The keys go
through the desktop's remote control service, which asks the person each time.
"""
from __future__ import annotations

import time

import hands

SUPER, ENTER, ESCAPE, LEFT, RIGHT = 0xFFEB, 0xFF0D, 0xFF1B, 0xFF51, 0xFF53
ANSWER_WITHIN = 60      # seconds to answer the permission window


class Keys(hands.Pointer):
    """The keyboard instead of the pointer, through the same service."""

    DEVICES = 1

    def tap(self, key: int, held: int = 0) -> None:
        order = [(held, 1)] * bool(held) + [(key, 1), (key, 0)] + [(held, 0)] * bool(held)
        for symbol, down in order:
            if self.closed:
                raise hands.HandError("The desktop stopped keyboard control, so I left it there.")
            self._notify("NotifyKeyboardKeysym", "iu", symbol, down)
            self.pump()
            time.sleep(0.03)

    def write(self, text: str) -> None:
        for letter in text.lower():
            code = ord(letter)
            self.tap(code if code < 256 else 0x1000000 + code)


def side_by_side(left: str, right: str, keys=Keys, wait=time.sleep) -> None:
    """left and right are app names as the apps menu shows them."""
    began = time.monotonic()

    def waiting():
        if time.monotonic() - began > ANSWER_WITHIN:
            raise hands.HandError("Nobody answered the permission window, so I left the windows alone.")
    try:
        k = keys()
    except hands.HandError as e:
        raise hands.HandError(str(e).replace("pointer", "keyboard")) from e
    try:
        k.prepare(waiting)
        k.start(waiting)
        wait(0.6)                       # the permission window goes away
        for name, side in ((left, LEFT), (right, RIGHT)):
            k.tap(SUPER)
            wait(0.9)
            k.write(name)
            wait(1.2)
            k.tap(ENTER)                # brings the app forward, or starts it
            wait(3.5)
            k.tap(side, held=SUPER)
            wait(0.6)
            if side == LEFT:
                k.tap(ESCAPE)           # Ubuntu offers windows for the other half
                wait(0.3)
    finally:
        k.close()
