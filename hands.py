"""Hand control: move the pointer with your hand, pinch to click.

The camera is read by a helper process that keeps each picture in memory only
long enough to find the hand, then passes on four numbers: time, position and
how far apart the thumb and finger are. No picture is saved or sent anywhere.

  pictures   PyAV, in the same Python environment as the speech tools
  hand       two MediaPipe models from OpenCV Zoo (Apache 2.0), run on the CPU
  pointer    the desktop's remote control portal, which asks the person first
"""
from __future__ import annotations

import json
import math
import os
import secrets
import select
import subprocess
import sys
import threading
import time
from pathlib import Path

MODELS = Path.home() / ".local/share/jarvis/models"
PALM = MODELS / "palm_detection_mediapipe_2023feb.onnx"
HAND = MODELS / "handpose_estimation_mediapipe_2023feb.onnx"
PYTHONS = [Path.home() / ".venvs/jarvis/bin/python", Path.home() / ".venvs/mitsu/bin/python"]

# Pointer distance for a hand crossing the whole picture, before speeding up.
SPEEDS = {"slow": 2200, "normal": 3600, "fast": 5400}
PINCH, UNPINCH = 0.34, 0.50    # thumb to fingertip, compared with the palm's length
NEAR = 0.42                    # fingers this close may be about to pinch, so the pointer holds still
SETTLE = 0.15                  # and for this long after letting go
HOLD = 0.25                    # a pinch held longer than this drags as soon as the hand moves
DRAG = 0.008                   # how far that is, so a slow click stays a click
LOST = 0.3                     # a hand missing this long lets go of the button
EDGE = 0.15                    # this close to the picture's edge the pointer glides on by itself
EDGE_LOST = 1.5                # a hand that slipped out over the edge gets this long to come back
TURN = 0.012                   # moving back this far stops the glide
HEIGHT = 0.75                  # the camera's pictures are 640 x 480
IDLE_OFF = 180                 # camera off after this long without a hand
LEFT_BUTTON = 0x110


class HandError(Exception):
    """A problem worth showing to the person, in plain words."""


def _python() -> str:
    """A Python that can read the camera and run the models, or ''."""
    for python in PYTHONS:
        site = python.parent.parent
        if python.exists() and all(any(site.glob(f"lib/python*/site-packages/{name}"))
                                   for name in ("av", "onnxruntime")):
            return str(python)
    return ""


def available() -> bool:
    return bool(PALM.exists() and HAND.exists() and _python()
                and any(Path("/dev").glob("video*")))


# ---- from hand positions to pointer movements -----------------------------

class Smooth:
    """One Euro filter: steady when slow, quick to follow when fast."""

    def __init__(self):
        self.value = self.time = None
        self.slope = 0.0

    @staticmethod
    def _share(cutoff: float, gap: float) -> float:
        r = 2 * math.pi * cutoff * gap
        return r / (r + 1)

    def add(self, value: float, now: float) -> float:
        if self.value is None:
            self.value, self.time = value, now
            return value
        gap = max(now - self.time, 1e-3)
        self.slope += self._share(1.0, gap) * ((value - self.value) / gap - self.slope)
        self.value += self._share(2.5 + 25 * abs(self.slope), gap) * (value - self.value)
        self.time = now
        return self.value


class Gestures:
    """Turns hand positions into ("move", dx, dy) and ("button", down)."""

    def __init__(self, speed: float = SPEEDS["normal"]):
        self.speed = speed
        self.down = False
        self.dragging = False
        self.seen = None           # when the hand was last in view
        self.pinched_at = 0.0
        self.close = 0             # pictures in a row that look like a pinch
        self.out = 0.0             # how far into the edge the hand was last seen
        self._forget()

    def _forget(self) -> None:
        self.x, self.y, self.last = Smooth(), Smooth(), None
        self.spot = None           # where the hand was when it pinched
        self.pushing = [None, None]     # per direction: (gliding, how far out it turned round)

    @property
    def at_edge(self) -> bool:
        """The hand is, or was when last seen, about to leave the picture."""
        return self.out > 0

    def _glide(self, way: int, at: float, far: float) -> float:
        """-1 to 1: how fast to go on by itself. Only a hand that moved outwards starts it, so one
        resting low in the picture doesn't, and moving back a little stops it."""
        side, depth = (-1, EDGE - at) if at < far / 2 else (1, at - far + EDGE)
        if depth <= 0:
            self.pushing[way] = (True, 0.0)
            return 0.0
        on, turn = self.pushing[way] or (False, depth)
        turn = max(turn, depth) if on else min(turn, depth)
        if abs(depth - turn) > TURN:
            on, turn = not on, depth
        self.pushing[way] = (on, turn)
        return side * min(1.0, 0.3 + depth / EDGE) if on else 0.0

    def release(self) -> list[tuple]:
        if not self.down:
            return []
        self.down = self.dragging = False
        return [("button", False)]

    def add(self, now: float, hand: tuple | None) -> list[tuple]:
        """hand is (x, y, pinch), measured in picture widths, or None."""
        if hand is None:
            self.close = 0
            if self.seen is not None and now - self.seen > (EDGE_LOST if self.at_edge else LOST):
                self.seen, self.out = None, 0.0
                self._forget()     # so the pointer doesn't jump when it returns
                return self.release()
            return []
        if self.seen is not None and now - self.seen > LOST:
            self._forget()         # back from over the edge: go on from here, still holding on
        self.seen = now
        x, y, pinch = hand
        self.out = max(EDGE - x, x - 1 + EDGE, EDGE - y, y - HEIGHT + EDGE, 0.0)
        x, y = self.x.add(x, now), self.y.add(y, now)
        out = []
        self.close = self.close + 1 if pinch < PINCH else 0
        if not self.down and self.close >= 2:
            self.down, self.pinched_at, self.spot = True, now, (x, y)
            out.append(("button", True))
        elif self.down and pinch > UNPINCH:
            self.pinched_at = now
            out += self.release()
        if self.last:
            gap = max(now - self.last[2], 1e-3)
            dx, dy = x - self.last[0], y - self.last[1]
            # A quick pinch is a click right where the pointer is. Held, it becomes a drag.
            if self.down and not self.dragging:
                self.spot = self.spot or (x, y)
                self.dragging = (now - self.pinched_at >= HOLD
                                 and math.hypot(x - self.spot[0], y - self.spot[1]) > DRAG)
            # Fingers closing or opening nudge the hand, so hold still then.
            settling = (not self.dragging if self.down
                        else pinch < NEAR or now - self.pinched_at < SETTLE)
            if not settling:
                gain = self.speed * min(2.2, 0.4 + 2.2 * math.hypot(dx, dy) / gap)
                # The camera faces the person, so left and right are swapped.
                if abs(dx) + abs(dy) > 1e-5:
                    out.append(("move", -dx * gain, dy * gain))
                run = self.speed * 0.3 * min(gap, 0.1)
                across, along = -self._glide(0, x, 1.0) * run, self._glide(1, y, HEIGHT) * run
                if across or along:
                    out.append(("move", across, along))
        self.last = (x, y, now)
        return out


# ---- the pointer ----------------------------------------------------------

class Pointer:
    """Mouse control through the desktop portal. Used from one thread only."""

    BUS, PATH = "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop"
    REMOTE = "org.freedesktop.portal.RemoteDesktop"
    DEVICES = 2                    # 2 is the pointer, 1 the keyboard

    def __init__(self):
        try:
            from gi.repository import Gio, GLib
        except ImportError as e:
            raise HandError("Hand control needs a Linux desktop.") from e
        self.Gio, self.GLib = Gio, GLib
        self.context = GLib.MainContext.new()
        self.context.push_thread_default()
        self.session, self.closed, self.watches = "", False, []
        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except GLib.Error as e:
            self.context.pop_thread_default()
            raise HandError("Can't reach the desktop's pointer service.") from e

    def _watch(self, interface: str, signal: str, path: str, handle) -> int:
        number = self.bus.signal_subscribe(
            self.BUS, interface, signal, path, None, self.Gio.DBusSignalFlags.NONE,
            lambda *a: handle(a[5].unpack()))
        self.watches.append(number)
        return number

    def _request(self, method: str, kinds: str, before: tuple, options: dict, waiting):
        """Call a portal method and yield until it is answered."""
        V = self.GLib.Variant
        token = "jarvis" + secrets.token_hex(6)
        me = self.bus.get_unique_name()[1:].replace(".", "_")
        path = f"{self.PATH}/request/{me}/{token}"
        answers = []
        self._watch("org.freedesktop.portal.Request", "Response", path, answers.append)
        options = options | {"handle_token": V("s", token)}
        try:
            self.bus.call_sync(self.BUS, self.PATH, self.REMOTE, method,
                               V(f"({kinds}a{{sv}})", (*before, options)), None,
                               self.Gio.DBusCallFlags.NONE, 10_000, None)
        except self.GLib.Error as e:
            raise HandError("This desktop doesn't offer pointer control.") from e
        try:
            while not answers:
                self.pump()
                if self.closed:
                    raise HandError("The desktop closed pointer control.")
                if not answers:
                    waiting()
                    time.sleep(0.05)
        except BaseException:
            self._quiet(path, "org.freedesktop.portal.Request")   # take the dialog away
            raise
        code, result = answers[0]
        if code:
            raise HandError("Hand control wasn't allowed, so it stays off.")
        return result

    def _quiet(self, path: str, interface: str) -> None:
        try:
            self.bus.call_sync(self.BUS, path, interface, "Close", None, None,
                               self.Gio.DBusCallFlags.NONE, 2000, None)
        except self.GLib.Error:
            pass    # it was already gone

    def prepare(self, waiting=lambda: None) -> None:
        V = self.GLib.Variant
        made = self._request("CreateSession", "", (), {
            "session_handle_token": V("s", "jarvis" + secrets.token_hex(6))}, waiting)
        self.session = made["session_handle"]
        self._watch("org.freedesktop.portal.Session", "Closed", self.session,
                    lambda _: setattr(self, "closed", True))
        self._request("SelectDevices", "o", (self.session,), {"types": V("u", self.DEVICES)}, waiting)

    def start(self, waiting=lambda: None) -> None:
        """Shows the desktop's own question and waits for the person's answer."""
        result = self._request("Start", "os", (self.session, ""), {}, waiting)
        if not result.get("devices", 0) & self.DEVICES:
            raise HandError(f"{'Pointer' if self.DEVICES == 2 else 'Keyboard'} control wasn't switched on in the permission window.")

    def pump(self) -> None:
        while self.context.iteration(False):
            pass

    def _notify(self, method: str, kinds: str, *values) -> None:
        self.bus.call(self.BUS, self.PATH, self.REMOTE, method,
                      self.GLib.Variant(f"(oa{{sv}}{kinds})", (self.session, {}, *values)),
                      None, self.Gio.DBusCallFlags.NONE, 1000, None, None)

    def do(self, step: tuple) -> None:
        if step[0] == "move":
            self._notify("NotifyPointerMotion", "dd", step[1], step[2])
        else:
            self._notify("NotifyPointerButton", "iu", LEFT_BUTTON, int(step[1]))

    def close(self) -> None:
        if self.session:
            self._quiet(self.session, "org.freedesktop.portal.Session")
        for number in self.watches:
            self.bus.signal_unsubscribe(number)
        self.context.pop_thread_default()


# ---- running it -----------------------------------------------------------

class Control:
    def __init__(self):
        self.busy = threading.Lock()
        self.stopping = threading.Event()

    def stop(self) -> None:
        self.stopping.set()

    def run(self, speed: str, tell) -> None:
        """Runs until stop(). tell(**event) reports progress to the page, and
        raises when the page has gone, which also ends hand control."""
        if not available():
            raise HandError("Hand control needs a camera and its two model files.")
        if not self.busy.acquire(blocking=False):
            raise HandError("Hand control is already on.")
        pointer = camera = None
        try:
            self.stopping.clear()
            told = 0.0

            def waiting():
                nonlocal told
                if self.stopping.is_set():
                    raise InterruptedError
                if time.monotonic() - told > 1:
                    told = time.monotonic()
                    tell(asking=True)

            pointer = Pointer()
            pointer.prepare(waiting)
            pointer.start(waiting)
            # Only now, with the person's yes, does the camera come on.
            camera = subprocess.Popen([_python(), str(Path(__file__).resolve()), "--helper"],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL)
            self._follow(pointer, camera, Gestures(SPEEDS.get(speed, SPEEDS["normal"])), tell)
        except InterruptedError:
            pass
        finally:
            try:
                if camera:
                    camera.kill()
                    camera.wait()
                    camera.stdin.close()
                    camera.stdout.close()
            finally:
                if pointer:
                    pointer.close()      # also lets go of a held button
                self.busy.release()

    def _follow(self, pointer, camera, gestures, tell) -> None:
        rest, shown, told = b"", None, 0.0
        opened = last_hand = time.monotonic()
        got_picture = False
        try:
            while not self.stopping.is_set():
                pointer.pump()
                if pointer.closed:
                    raise HandError("Hand control was stopped from the desktop.")
                now = time.monotonic()
                steps = []
                if select.select([camera.stdout], [], [], 0.1)[0]:
                    data = os.read(camera.stdout.fileno(), 65536)
                    if not data:
                        raise HandError("The camera stopped unexpectedly.")
                    *lines, rest = (rest + data).split(b"\n")
                    for line in lines:
                        seen = json.loads(line)
                        if "error" in seen:
                            raise HandError(seen["error"])
                        got_picture = True
                        hand = seen["hand"]
                        if hand:
                            last_hand = now
                        steps += gestures.add(seen["time"], hand)
                elif now - last_hand > LOST:
                    steps = gestures.release()     # the camera has stalled
                for step in steps:
                    pointer.do(step)
                if not got_picture and now - opened > 15:
                    raise HandError("The camera didn't send any pictures.")
                if now - last_hand > IDLE_OFF:
                    raise HandError("No hand for three minutes, so the camera is off again.")
                state = {"camera": got_picture, "hand": gestures.seen is not None, "edge": gestures.at_edge,
                         "pinch": gestures.down, "drag": gestures.dragging}
                if state != shown or now - told > 1:
                    shown, told = state, now
                    tell(**state)
        finally:
            for step in gestures.release():
                pointer.do(step)


control = Control()


# ---- the helper: camera in, hand positions out ----------------------------

class Tracker:
    """Finds one hand in a picture and follows it from picture to picture."""

    def __init__(self):
        import numpy as np
        import onnxruntime as ort
        self.np = np
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.palm, self.hand = (ort.InferenceSession(
            str(f), options, providers=["CPUExecutionProvider"]) for f in (PALM, HAND))
        spots = []
        for cells, each in ((24, 2), (12, 6)):
            y, x = np.mgrid[:cells, :cells]
            grid = (np.stack([x, y], -1).reshape(-1, 2) + 0.5) / cells
            spots.append(np.repeat(grid, each, 0))
        self.anchors = np.concatenate(spots).astype(np.float32)
        self.area = None        # (centre, up direction, size) of the hand
        self.unsure = 0         # pictures in a row without it, while still looking in the same place

    def _cut(self, picture, centre, up, size, pixels):
        """A turned square of the picture, resized to pixels x pixels."""
        np = self.np
        line = ((np.arange(pixels, dtype=np.float32) + 0.5) / pixels - 0.5) * float(size)
        up = float(up[0]), float(up[1])
        right, down = (-up[1], up[0]), (-up[0], -up[1])
        x = float(centre[0]) + line[None, :] * right[0] + line[:, None] * down[0] - 0.5
        y = float(centre[1]) + line[None, :] * right[1] + line[:, None] * down[1] - 0.5
        height, width = picture.shape[:2]
        inside = (x >= 0) & (y >= 0) & (x < width - 1) & (y < height - 1)
        x, y = np.clip(x, 0, width - 1.001), np.clip(y, 0, height - 1.001)
        x0, y0 = x.astype(np.int32), y.astype(np.int32)
        fx, fy = (x - x0).astype(np.float32), (y - y0).astype(np.float32)
        at, flat = y0 * width + x0, picture.reshape(-1, 3)
        out = np.zeros((pixels, pixels, 3), np.float32)
        # Blend the four nearest dots.
        for step, share in ((0, (1 - fx) * (1 - fy)), (1, fx * (1 - fy)),
                            (width, (1 - fx) * fy), (width + 1, fx * fy)):
            out += flat.take(at + step, 0) * (share * inside / 255).astype(np.float32)[..., None]
        return out[None]

    def _find(self, picture):
        np = self.np
        height, width = picture.shape[:2]
        size = max(height, width)
        middle = np.array([width / 2, height / 2], np.float32)
        seen = self._cut(picture, middle, (0.0, -1.0), size, 192)
        boxes, scores = self.palm.run(None, {self.palm.get_inputs()[0].name: seen})
        best = int(scores[0, :, 0].argmax())
        if scores[0, best, 0] < 0.4:       # about 60 percent sure
            return None
        raw, anchor = boxes[0, best] / 192, self.anchors[best]
        to_picture = lambda p: (p + anchor - 0.5) * size + middle
        wrist, knuckle = to_picture(raw[4:6]), to_picture(raw[8:10])
        up = (knuckle - wrist) / max(float(np.hypot(*(knuckle - wrist))), 1e-3)
        long = float(max(raw[2:4])) * size
        return to_picture(raw[:2]) + up * long * 0.5, up, long * 2.6

    def _points(self, picture, area, sure_enough=0.5):
        np = self.np
        centre, up, size = area
        points, sure, *_ = self.hand.run(None, {
            self.hand.get_inputs()[0].name: self._cut(picture, centre, up, size, 224)})
        if sure[0, 0] < sure_enough:
            return None
        p = points[0].reshape(21, 3) / 224 * size
        right, down = np.array([-up[1], up[0]]), -up
        p[:, :2] = centre + (p[:, :1] - size / 2) * right + (p[:, 1:2] - size / 2) * down
        return p

    def _next_area(self, p):
        np = self.np
        ahead = (p[5, :2] + p[13, :2]) / 4 + p[9, :2] / 2 - p[0, :2]
        up = ahead / max(float(np.hypot(*ahead)), 1e-3)
        right = np.array([-up[1], up[0]])
        q = p[[0, 1, 2, 3, 5, 6, 9, 10, 13, 14, 17, 18], :2]
        across, along = q @ right, q @ up
        wide, tall = np.ptp(across), np.ptp(along)
        centre = (right * (across.max() + across.min()) / 2
                  + up * ((along.max() + along.min()) / 2 + tall * 0.1))
        return centre, up, float(max(wide, tall)) * 2.0

    def look(self, picture):
        """(x, y, pinch) in picture widths, or None."""
        np = self.np
        # A hand partly out of the picture is harder to be sure of, so one that is being followed
        # needs less proof, and is looked for in the same place for a few pictures more.
        kept, p = self.area, None
        if kept:
            p = self._points(picture, kept, 0.3)
        if p is None and (not kept or self.unsure >= 3):
            self.area = area = self._find(picture)
            p = None if area is None else self._points(picture, area)
            if p is None:
                self.area = None
        if p is None:
            self.unsure += 1
            return None
        self.unsure = 0
        self.area = self._next_area(p)
        width = picture.shape[1]
        palm = p[[0, 5, 9, 13, 17], :2].mean(0) / width
        pinch = np.linalg.norm(p[4] - p[8]) / max(float(np.linalg.norm(p[0] - p[9])), 1e-3)
        return round(float(palm[0]), 5), round(float(palm[1]), 5), round(float(pinch), 3)


def _helper() -> None:
    def say(**data):
        print(json.dumps(data), flush=True)

    # When the app goes away, however that happens, the camera goes off too.
    threading.Thread(target=lambda: (sys.stdin.buffer.read(), os._exit(0)), daemon=True).start()
    import av
    tracker = Tracker()
    device = next((f"/dev/video{n}" for n in range(10) if os.path.exists(f"/dev/video{n}")), "")
    newest, fresh = [], threading.Condition()

    def read():
        """Keeps only the newest picture, so the pointer never lags behind."""
        problem = "The camera stopped sending pictures."
        try:
            with av.open(device, format="v4l2", timeout=10, options={
                    "video_size": "640x480", "framerate": "30", "input_format": "mjpeg"}) as camera:
                for frame in camera.decode(video=0):
                    with fresh:
                        newest[:] = [(time.monotonic(), frame)]
                        fresh.notify()
        except PermissionError:
            problem = "This account isn't allowed to use the camera."
        except OSError as e:
            problem = ("Another app is using the camera. Close it and try again."
                       if e.errno == 16 else "The camera could not be opened.")
        with fresh:
            newest[:] = [(0, problem)]
            fresh.notify()

    threading.Thread(target=read, daemon=True).start()
    looked = 0.0
    while True:
        with fresh:
            fresh.wait_for(lambda: newest)
            when, frame = newest.pop()
        if isinstance(frame, str):
            say(error=frame)
            return
        # Looking for a new hand is the slow part, so do it less often.
        if not tracker.area and when - looked < 0.12:
            continue
        looked = when
        say(time=round(when, 4), hand=tracker.look(frame.to_ndarray(format="rgb24")))


if __name__ == "__main__" and "--helper" in sys.argv:
    _helper()
