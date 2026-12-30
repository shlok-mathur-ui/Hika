"""Hika, a pixel-art girl: one picture of 80 x 80 dots (chibi.png), with parts that move.

draw(ctx, pose) paints her standing on (0, 0), about 420 units tall, y going down.
Nothing here opens a window, so she can be drawn anywhere.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

try:
    import cairo
except ImportError:            # no drawing on this computer; hika.available() says so
    cairo = None

DOT = 6.4                                     # how large one of her dots is
SHOULDER, STICK = 212, 178                    # as in hika.py: where he points from, and how far
FACE, LASH, LIP, SLEEVE, LINE = (.99, .89, .79), (.20, .07, .14), (.55, .16, .20), (.93, .67, .61), (.27, .11, .19)
_dots: dict = {}                              # her pictures so far; "" is the whole one


@dataclass
class Pose:
    time: float = 0.0
    mouth: float = 0.0        # 0 closed to 1 wide open
    blink: float = 0.0        # 0 open to 1 shut
    walk: float = 0.0         # 0 standing to 1 walking
    step: float = 0.0         # where he is in his step, in radians
    face: float = 1.0         # 1 looks right, -1 left; in between while turning
    look: tuple = (0.0, 0.0)  # where his eyes go, -1 to 1 each way
    point: float = 0.0        # 0 arm down to 1 holding out his stick
    aim: float = 0.0          # direction of the stick in radians, on screen
    wave: float = 0.0         # 0 to 1, a raised, waving hand
    mood: str = "calm"        # calm, happy, thinking, listening or annoyed
    bubble: str = ""          # a few words shown above her head, or ""


def _soft(c, x, y, wide, tall, color, alpha):
    """A blurred spot of light or shadow."""
    c.save()
    c.translate(x, y)
    c.scale(wide, tall)
    spot = cairo.RadialGradient(0, 0, 0, 0, 0, 1)
    spot.add_color_stop_rgba(0, *color, alpha)
    spot.add_color_stop_rgba(.55, *color, alpha * .5)
    spot.add_color_stop_rgba(1, *color, 0)
    c.set_source(spot)
    c.arc(0, 0, 1, 0, 7)
    c.fill()
    c.restore()


def _dotted(legs: int, breath: int, sway: int, blink: int, mouth: int, wave: int, brows: int):
    """Her picture in one position. The few there are get kept, so drawing her costs next to nothing."""
    key = (legs, breath, sway, blink, mouth, wave, brows)
    if key in _dots:
        return _dots[key]
    if "" not in _dots:
        _dots[""] = cairo.ImageSurface.create_from_png(str(Path(__file__).with_name("chibi.png")))
    whole, made = _dots[""], cairo.ImageSurface(cairo.FORMAT_ARGB32, 84, 84)
    c = cairo.Context(made)
    c.set_antialias(cairo.ANTIALIAS_NONE)

    def part(x, y, wide, tall, dx=0, dy=0):
        c.set_source_surface(whole, 2 + dx, 2 + dy)
        c.get_source().set_filter(cairo.FILTER_NEAREST)
        c.rectangle(2 + x + dx, 2 + y + dy, wide, tall)
        c.fill()

    def dot(color, x, y, wide=1, tall=1):
        c.set_source_rgb(*color)
        c.rectangle(2 + x, 2 + y + breath, wide, tall)
        c.fill()
    part(29, 64, 10, 8, 0, -2 if legs == 1 else 0)          # her feet, lifted in turn
    part(39, 64, 11, 8, 0, -2 if legs == 2 else 0)
    part(0, 0, 80, 46, 0, breath)
    part(0, 46, 55, 18, 0, breath)
    for y in range(46, 64):                                 # her long hair swings from the top
        part(55, y, 25, 1, round(sway * (y - 45) / 18), breath)
    if blink:
        shut = 6 if blink == 2 else 3                       # rows the lid has come down
        for x, wide in ((25, 6), (41, 6)):
            dot(FACE, x, 34, wide, shut)
            dot(LASH, x, 34 + shut, wide)
            if blink == 2:
                dot(FACE, x, 41, wide, 2)
                dot(LASH, x - 1 if x == 25 else x + wide, 39)
    if mouth == 1:
        dot(LIP, 34, 44, 3)
    elif mouth:
        dot(LIP, 34, 43, 3, mouth)
        dot(LIP, 33, 44, 5, max(1, mouth - 2))
        if mouth > 2:
            dot((.93, .50, .48), 34, 42 + mouth, 3)
    if brows:                                               # angry eyebrows, for an annoyed look
        for x, y in ((25, 31), (27, 32), (29, 33)):
            dot(LASH, x, y, 3)
        for x, y in ((45, 31), (43, 32), (41, 33)):
            dot(LASH, x, y, 3)
    if wave:                                                # an arm held up in front of her hair, waving
        arm = [(29 - i * 1.5 + ((wave - 2) * (i - 4) * .5 if i > 4 else 0), 56 - i * 1.3) for i in range(9)]
        for grown in (1, 0):
            for i, (x, y) in enumerate(arm):
                dot(LINE if grown else FACE if i > 6 else SLEEVE, round(x) - grown, round(y) - grown, 4 + 2 * grown, 4 + 2 * grown)
    _dots[key] = made
    return made


def draw(c, pose: Pose) -> None:
    t, sin = pose.time, math.sin
    walking = pose.walk > .05
    legs = (1 if sin(pose.step) > 0 else 2) if walking else 0
    hop = -DOT if walking and abs(sin(pose.step)) > .6 or pose.mouth > .5 and sin(t * 9) > .3 else 0
    wave = (1 + round(1 + sin(t * 11))) if pose.wave > .4 else 0
    picture = _dotted(legs, 0 if walking or sin(t * 2.1) > -.2 else 1, round(1.4 * sin(t * (1.6 + 3 * pose.walk))),
                      2 if pose.blink > .75 else 1 if pose.blink > .3 else 0,
                      min(4, math.ceil(pose.mouth * 4.5 - .3)) if pose.mouth > .08 else 0, wave,
                      1 if pose.mood == "annoyed" else 0)
    turn = max(-1.0, min(1.0, pose.face))
    _soft(c, 0, 0, 118, 15, (0, 0, .05), .4)
    c.save()
    c.scale(math.copysign(max(.12, abs(turn)), turn if turn else 1) * DOT, DOT)
    # Her feet stand on row 71, her middle is at column 40.
    c.set_source_surface(picture, -42, -73 + hop / DOT)
    c.get_source().set_filter(cairo.FILTER_NEAREST)
    c.paint()
    c.restore()
    if pose.point > .05:                                    # the stick, from her hand to where he would point
        side = math.copysign(1, math.cos(pose.aim))
        x, y = side * 62, -104
        tip = STICK * pose.point
        to = (math.cos(pose.aim) * tip, -SHOULDER + math.sin(pose.aim) * tip)
        c.set_line_cap(cairo.LINE_CAP_ROUND)
        for color, wide in ((LINE, 9), ((.80, .55, .30), 5)):
            c.set_source_rgb(*color)
            c.set_line_width(wide)
            c.move_to(x, y)
            c.line_to(*to)
            c.stroke()
        for color, size in ((LINE, 26), (FACE, 17)):
            c.set_source_rgb(*color)
            c.rectangle(x - size / 2, y - size / 2, size, size)
            c.fill()
    if pose.mood == "thinking":
        for i in range(3):
            c.set_source_rgba(1, 1, 1, .95 if int(t * 3) % 3 == i else .5)
            c.rectangle(-30 + i * 26, -424, 14, 14)
            c.fill()
    if pose.mood == "annoyed":
        _anger(c, t)
    if pose.bubble:
        _bubble(c, pose.bubble, t)


def _round(c, x, y, w, h, r):
    c.new_sub_path()
    c.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    c.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    c.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    c.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    c.close_path()


def _anger(c, t):
    """A small red anime anger mark that pulses, beside her head."""
    c.save()
    c.translate(86, -400)
    s = 1 + .12 * math.sin(t * 9)
    c.scale(s, s)
    c.set_source_rgb(.86, .12, .16)
    c.set_line_width(5)
    c.set_line_cap(cairo.LINE_CAP_ROUND)
    for a in range(3):
        c.save()
        c.rotate(a * 2.094)
        c.move_to(-5, -14)
        c.line_to(0, -6)
        c.line_to(5, -14)
        c.stroke()
        c.restore()
    c.restore()


def _bubble(c, text, t):
    """A small speech bubble above her head."""
    text = " ".join(text.split())[:22]
    if not text:
        return
    c.save()
    c.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    c.set_font_size(26)
    xb, yb, tw, th, _, _ = c.text_extents(text)
    padx, pady, r = 18, 12, 14
    w, h = min(tw + 2 * padx, 320), th + 2 * pady
    bottom = -436 + math.sin(t * 3) * 3
    x, y = -w / 2, bottom - h
    _round(c, x, y, w, h, r)
    c.set_source_rgba(1, 1, 1, .96)
    c.fill_preserve()
    c.set_source_rgba(.45, .25, .4, .85)
    c.set_line_width(3)
    c.stroke()
    c.set_source_rgba(1, 1, 1, .96)
    c.move_to(-9, bottom - 2)
    c.line_to(2, bottom + 14)
    c.line_to(9, bottom - 2)
    c.close_path()
    c.fill()
    c.set_source_rgb(.22, .09, .17)
    c.move_to(-tw / 2 - xb, y + pady - yb)
    c.show_text(text)
    c.restore()
