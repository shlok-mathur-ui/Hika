"""Find and talk to boards on a USB cable — an Arduino R4 or Uno, a clone, a sensor — with
no extra installs.

Finding them reads /dev and /sys only; it never opens a port, because opening one raises DTR
and restarts a classic Uno (motors or relays may twitch). The link to an opened board uses
termios, all from the standard library. Hika reads what a board sends and can send it the exact
lines the person types. What the board does with those is up to the sketch running on it: to
switch a pin or read a sensor, the board must run code that listens on its serial port.

One board is connected at a time, with an exclusive lock so nothing else grabs it. Reading is
harmless; the only thing sent is the lines the person asks to send. Nothing here touches a
network, and board output is never trusted or run.
"""
from __future__ import annotations

import codecs
import errno
import fcntl
import glob
import os
import re
import secrets
import select
import termios
import threading
import time
from pathlib import Path

# Tried in this order when the person names no speed. Boards with native USB ignore it.
GUESSES = (115200, 9600, 57600)
# A fixed, safe set. 1200 (and 300) are deliberately absent: opening/closing at 1200 on a
# native-USB board like the R4 Minima is the signal to drop into the bootloader.
BAUDS = {9600: termios.B9600, 19200: termios.B19200, 38400: termios.B38400,
         57600: termios.B57600, 115200: termios.B115200, 230400: termios.B230400}

# USB makers we can name on sight, by idVendor. The board's own USB product string, when it
# has one, is used first and is more exact (e.g. "UNO R4 Minima"). A bare serial-bridge chip
# (CH340/FTDI/CP210x) is named as such, never guessed to be an Arduino — those chips sit in
# printers and many other gadgets too.
VENDORS = {"2341": "Arduino", "2a03": "Arduino", "2e8a": "Raspberry Pi Pico",
           "1b4f": "SparkFun", "239a": "Adafruit", "16c0": "Teensy", "03eb": "Atmel"}
BRIDGES = {"1a86": "USB serial device (CH340)", "0403": "USB serial device (FTDI)",
           "10c4": "USB serial device (CP210x)"}


# ---- finding boards (read-only; never opens a port) -------------------------

def _usb(name: str) -> dict:
    """The USB facts behind a /dev/tty* device: maker, product and ids, from /sys."""
    try:
        node = Path("/sys/class/tty", name, "device").resolve()
    except OSError:
        return {}
    for _ in range(8):                                   # walk up to the USB device itself
        if (node / "idVendor").exists():
            read = lambda f: (node / f).read_text().strip() if (node / f).exists() else ""
            return {"vid": read("idVendor").lower(), "pid": read("idProduct").lower(),
                    "maker": read("manufacturer"), "product": read("product")}
        if node.parent == node:
            break
        node = node.parent
    return {}


def _name(info: dict) -> str:
    """A friendly name for a board from its USB facts. Honest: a plain bridge chip is not
    called an Arduino."""
    product = (info.get("product") or "").strip()
    vid = info.get("vid", "")
    if product:
        maker = (info.get("maker") or "").strip() or VENDORS.get(vid, "")
        if maker and maker.lower() not in product.lower() and "arduino" not in product.lower():
            return f"{maker} {product}"
        return product
    if vid in VENDORS:                                   # a known maker, no product string
        return f"{VENDORS[vid]} board"
    if vid in BRIDGES:
        return BRIDGES[vid]
    return (info.get("maker") or "").strip() or "USB serial device"


def scan() -> list[dict]:
    """Every board on a USB cable right now: its port path and a friendly name, newest-style
    native-USB ports (ttyACM) first. Reads /sys only — never opens a port. Empty when nothing
    is plugged in."""
    found = []
    for path in sorted(glob.glob("/dev/ttyACM*")) + sorted(glob.glob("/dev/ttyUSB*")):
        info = _usb(Path(path).name)
        found.append({"path": path, "name": _name(info),
                      "vid": info.get("vid", ""), "pid": info.get("pid", "")})
    return found


def describe(ports: list[dict]) -> str:
    """A sentence naming what's connected, for the chat."""
    if not ports:
        return ("I don't see any board on a USB cable. Plug it in, and on Linux make sure "
                "you're in the 'dialout' group so I'm allowed to open the port.")
    if len(ports) == 1:
        p = ports[0]
        return f"I can see {_a(p['name'])} on {p['path']}."
    lines = "\n".join(f"- {p['name']} on {p['path']}" for p in ports)
    return f"I can see {len(ports)} boards:\n{lines}"


def _a(name: str) -> str:
    return ("an " if name[:1].lower() in "aeio" else "a ") + name


def _safe_port(path: str) -> str:
    """Accept only a real serial node this machine is showing. The caller must pass a path from
    scan(), never one from a web page; this is the backstop."""
    if path not in {p["path"] for p in scan()}:
        raise BoardError(f"{path} isn't a board I can see. Ask me to scan again.")
    real = os.path.realpath(path)
    if not (real.startswith("/dev/ttyACM") or real.startswith("/dev/ttyUSB")):
        raise BoardError(f"{path} doesn't point at a serial port.")
    return real


# ---- talking to one board ---------------------------------------------------

_link: "Link | None" = None
_owner: "str | None" = None
_guard = threading.RLock()         # opening and closing happen one at a time
_offers: dict[str, tuple] = {}     # one-time connection tokens -> (path, baud, name, when)
OFFER_LIFE = 300                   # seconds a connection offer stays good
LINE = 200                         # the longest line that can be sent
# Readings the board prints, like "S light=512 pot=300 dist=45" or "joyx=512 joyy=498". Board
# output is untrusted, so the number of keys kept and their sizes are capped.
_KV = re.compile(r"(?<!\S)([A-Za-z][A-Za-z0-9_]{0,23})=(-?\d{1,6}(?:\.\d{1,3})?)(?=[\s,;]|$)")
MAX_KEYS = 40
READY = "READY hika-firmware"
_SENSORS = {"light", "pot", "dist"}   # a well-formed S line with these means the Hika sketch


class BoardError(Exception):
    """A problem worth showing the person in plain words."""


def stage(path: str, baud: int | None, name: str) -> str:
    """Hold a board the person was offered and hand back a one-time token. The monitor can
    open only the board Hika just offered, never a path the page chose."""
    path = _safe_port(path)
    for token, (_, _, _, when) in list(_offers.items()):
        if time.monotonic() - when > OFFER_LIFE:
            _offers.pop(token, None)
    token = secrets.token_urlsafe(16)
    _offers[token] = (path, baud, name, time.monotonic())
    return token


def take(token: str) -> tuple[str, int | None, str]:
    """Redeem a connection token once. Raises if it is unknown or stale."""
    item = _offers.pop(token if isinstance(token, str) else "", None)
    if not item or time.monotonic() - item[3] > OFFER_LIFE:
        raise BoardError("That connection offer expired. Ask me to connect again.")
    return item[0], item[1], item[2]


class Link:
    """An open serial line to one board. Raw 8N1. While it's open, nothing else on the machine
    can grab the same port. baud None means: work the speed out from what the board sends."""

    def __init__(self, path: str, baud: int | None = None, fd: int | None = None):
        self.path, self.auto, self.baud = path, baud is None, baud or GUESSES[0]
        self.key = secrets.token_urlsafe(8)              # tells this connection from any later one
        self.sent = False                                # has the person agreed to a send on it yet
        self.closed = False
        self.readings: dict[str, float] = {}             # latest key=value the board printed
        self.read_at: dict[str, float] = {}              # when each came, so an old one can be flagged
        self.firmware = False                            # running the recognised Hika sketch
        self._lock = threading.Lock()                    # never use the file after it is closed
        if fd is None:
            try:
                fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC)
            except OSError as e:
                raise self._open_error(path, e)
        self.fd = fd
        try:
            os.set_blocking(fd, False)
            fcntl.ioctl(fd, termios.TIOCEXCL)            # exclusive: block a second opener
            self.speed(self.baud)
        except (OSError, termios.error):
            self.close()
            raise BoardError(f"I couldn't set up {path}. Unplug the board, plug it in again and retry.")

    @staticmethod
    def _open_error(path: str, e: OSError) -> "BoardError":
        if isinstance(e, PermissionError) or e.errno == errno.EACCES:
            return BoardError(f"I'm not allowed to open {path}. On Linux, add yourself to the "
                              "'dialout' group (sudo usermod -aG dialout $USER), then log out "
                              "and back in. You'll need to run that yourself.")
        if e.errno in (errno.EBUSY, errno.EAGAIN):
            return BoardError(f"{path} is busy — something else (often ModemManager, briefly) "
                              "is holding it. Try again in a moment.")
        return BoardError(f"I couldn't open {path} ({e.__class__.__name__}). Is it still plugged in?")

    def speed(self, baud: int) -> None:
        iflag, oflag, cflag, lflag, _, _, cc = termios.tcgetattr(self.fd)
        cflag |= termios.CLOCAL | termios.CREAD | termios.CS8
        # Drop parity, 2 stop bits, flow control, and HUPCL so closing the port does NOT lower
        # DTR and restart a Uno. DTR stays asserted on open, which R4 sketches wait for.
        cflag &= ~(termios.PARENB | termios.CSTOPB | termios.CRTSCTS | termios.HUPCL)
        iflag = oflag = lflag = 0                        # raw: no echo, no translation, no signals
        cc = list(cc)
        cc[termios.VMIN], cc[termios.VTIME] = 1, 0       # so that an empty read means unplugged
        termios.tcsetattr(self.fd, termios.TCSANOW, [iflag, oflag, cflag, lflag, BAUDS[baud], BAUDS[baud], cc])
        self.baud = baud

    def retune(self, baud: int) -> None:
        """Change speed on the open port. Opening it again would restart the board."""
        with self._lock:
            if not self.closed:
                try:
                    self.speed(baud)
                    termios.tcflush(self.fd, termios.TCIFLUSH)
                except termios.error as e:
                    raise OSError(str(e))

    def read(self, n: int = 4096) -> bytes:
        """What has arrived, b"" when nothing has. Raises OSError once the board is gone."""
        with self._lock:
            if self.closed or not select.select([self.fd], [], [], 0)[0]:
                return b""
            try:
                data = os.read(self.fd, n)
            except BlockingIOError:
                return b""
        if not data:
            raise OSError("unplugged")
        return data

    def send(self, text: str) -> None:
        """Send exactly one line. A hidden second line would be a second command."""
        if not text.strip() or len(text) > LINE or not text.isprintable():
            raise BoardError(f"I can send one line of ordinary text, up to {LINE} characters.")
        data, until = (text + "\n").encode(), time.monotonic() + 2
        while data:
            with self._lock:
                if self.closed:
                    raise BoardError("The board was disconnected before I could send that.")
                try:
                    data = data[os.write(self.fd, data):]
                except BlockingIOError:
                    pass
            if data:
                if time.monotonic() > until:
                    raise BoardError("The board isn't taking what I send. Only part of it may have arrived.")
                time.sleep(0.02)

    def observe(self, lines) -> None:
        """Keep the latest key=value readings and notice the Hika sketch. Board output is
        untrusted: only short number values are kept, and the set of keys is capped. These
        live on the connection, so they vanish when it closes."""
        for line in lines:
            s = line.strip()
            if s == READY:
                self.firmware = True
                continue
            body = s[2:] if s[:2] == "S " else s
            pairs = _KV.findall(body)
            if not pairs:
                continue
            for k, v in pairs[:MAX_KEYS]:
                if len(self.readings) >= MAX_KEYS and k not in self.readings:
                    continue                             # full: don't let a flood add new keys
                self.readings[k] = float(v) if "." in v else int(v)
                self.read_at[k] = time.monotonic()
            if s[:2] == "S " and _SENSORS <= {k for k, _ in pairs}:
                self.firmware = True

    def age(self, key: str) -> float:
        """Seconds since this reading last arrived."""
        return time.monotonic() - self.read_at[key]

    def close(self) -> None:
        with self._lock:
            if not self.closed:
                self.closed = True
                try:
                    os.close(self.fd)
                except OSError:
                    pass


def open_board(path: str, baud: int | None = None, fd: int | None = None,
               owner: str | None = None) -> Link:
    """Open one board. `owner` tags who holds it (e.g. "hika-body"). Never takes the place of
    a board that is already open."""
    global _link, _owner
    with _guard:
        if _link is not None:
            raise BoardError("A board is already connected. Disconnect it first.")
        _link = Link(_safe_port(path) if fd is None else path, baud, fd=fd)
        _owner = owner
        return _link


def board() -> "Link | None":
    return _link


def reading() -> bool:
    return _link is not None


def owner() -> "str | None":
    """Who holds the open board, if anyone tagged it (e.g. "hika-body"). None when free."""
    return _owner


def close_board(link: "Link | None" = None) -> None:
    """Let go of the board, which also ends its reader. With link: only if it is still that one."""
    global _link, _owner
    with _guard:
        if _link is not None and link in (None, _link):
            _link.close()
            _link = _owner = None


def close_from_chat() -> None:
    """The Disconnect button: never takes the board from another part of Hika."""
    if _owner is None:
        close_board()


def _garbled(data: bytes) -> bool:
    """True when this looks like text read at the wrong speed."""
    text = data.decode("utf-8", "replace")
    return sum(c == "\ufffd" or not (c.isprintable() or c in "\r\n\t") for c in text) > len(text) * 0.2


def stream(link: Link, on_text, on_wait=lambda: None) -> str:
    """Pass the board's output on as it comes: on_text gets one or more whole lines, joined by
    newlines. Output is untrusted: it's decoded with errors replaced, and lines and the carry
    buffer are length-capped. on_wait() is called every idle second (either may raise to end
    it, e.g. when the page closes). Ends when the link is closed or the board is unplugged."""
    def show(lines):
        on_text("\n".join(line.rstrip("\r") for line in lines))

    decode = codecs.getincrementaldecoder("utf-8")("replace").decode
    buf, sample, quiet = "", b"", time.monotonic()
    guesses = list(GUESSES[1:]) if link.auto else None   # None once the speed is settled
    while not link.closed:
        try:
            data = link.read()
            if data:
                quiet = time.monotonic()
            idle = time.monotonic() - quiet > 1
            if guesses is not None:                      # hold the first bytes until they make sense
                sample += data
                data = b""
                if len(sample) >= 24 or (sample and idle):
                    if _garbled(sample) and guesses:
                        link.retune(guesses.pop(0))
                    else:
                        if _garbled(sample):
                            link.retune(GUESSES[0])
                            show(["[I can't read this. Connect again with the sketch's speed, like: connect to the arduino at 19200]"])
                        elif link.baud != GUESSES[0]:
                            show([f"[reading at {link.baud} baud]"])
                        data, guesses = sample, None
                    sample = b""
        except OSError:
            if buf:
                show([buf])
            show(["[the board was unplugged]"])
            return "gone"
        if data:
            *lines, buf = (buf + decode(data)).split("\n")
            while len(buf) > 4000:                       # a line with no end can't fill memory
                lines.append(buf[:4000])
                buf = buf[4000:]
            if lines:
                link.observe(lines)                      # track readings and recognise the sketch
                show(lines)
        if idle:
            quiet = time.monotonic()
            on_wait()
        time.sleep(0.03)
    if buf:
        show([buf])
    return "stopped"
