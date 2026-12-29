#!/usr/bin/env python3
"""Fire-Boltt (MoYoung protocol) client through BlueZ. Needs python3-dbus."""
import calendar, fcntl, json, os, struct, sys, time
from pathlib import Path
try:
    import dbus
except ImportError:      # no watch support on this computer
    dbus = None



def _address() -> str:
    """The watch's own Bluetooth address, kept outside the code so it isn't shared with it."""
    try: return str(json.loads((Path.home() / ".local/share/jarvis/watch.json").read_text())["address"])
    except (OSError, ValueError, KeyError, TypeError): return ""


MAC = _address()
DEV = "/org/bluez/hci0/dev_" + MAC.replace(":", "_")
U = dict(name="2a00", battery="2a19", firmware="2a26", software="2a28", maker="2a29", steps="fee1")
GATT = "org.bluez.GattCharacteristic1"


class WatchError(Exception):
    pass


class Watch:
    def __init__(self, wait=20):
        if dbus is None: raise WatchError("this computer has no Bluetooth support for Python (python3-dbus)")
        self.ear, self.inbox, self.listening, self.prepared = None, [], False, False
        self.lock = open(os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp", f"watch-{os.getuid()}.lock"), "a")
        try: self._start(wait)
        except BaseException: self.lock.close(); raise

    def _start(self, wait):
        """One program at a time: the watch cannot share its reply channel."""
        end = time.monotonic() + 60
        while True:
            try: fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB); break
            except BlockingIOError:
                if time.monotonic() > end: raise WatchError("the watch is busy, try again in a minute") from None
                time.sleep(0.2)
        try:
            self.bus = dbus.SystemBus(private=True)
            self._connect(wait)
        except dbus.DBusException as e:
            raise WatchError(f"cannot connect to watch: {e.get_dbus_message()}") from e

    def _connect(self, wait):
        om = dbus.Interface(self.bus.get_object("org.bluez", "/"), "org.freedesktop.DBus.ObjectManager")
        end, retry = time.monotonic() + wait, 0
        while True:
            objs = om.GetManagedObjects()
            dev = objs.get(DEV, {}).get("org.bluez.Device1")
            if dev is None: raise WatchError("watch is not paired with this PC")
            self.c = {str(i[GATT]["UUID"])[4:8]: p for p, i in objs.items() if p.startswith(DEV + "/") and GATT in i}
            if dev["Connected"] and dev["ServicesResolved"] and "fee2" in self.c and self._alive(): return
            if time.monotonic() > end:
                raise WatchError("watch control link is not available (asleep, out of range, or linked to a phone?)")
            if time.monotonic() >= retry:
                # Needed even when Connected is true: that can be the audio link alone.
                try: dbus.Interface(self.bus.get_object("org.bluez", DEV), "org.bluez.Device1").Connect(timeout=wait)
                except dbus.DBusException: pass  # busy or asleep: try again until the deadline
                retry = time.monotonic() + 4
            time.sleep(0.5)

    def _alive(self):
        """The controls stay listed after the link drops, so only a real read proves it is up."""
        try: return bool(self.read("2a19"))
        except WatchError: return False

    def __enter__(self): return self

    def __exit__(self, *a):
        if self.ear is not None: self.ear.close_sync(None)
        self.bus.close(); self.lock.close()

    def _char(self, uuid): return dbus.Interface(self.bus.get_object("org.bluez", self.c[uuid]), GATT)

    def _call(self, fn, *a):
        try: return fn(*a, timeout=6)
        except dbus.DBusException as e: raise WatchError(e.get_dbus_message()) from e

    def read(self, uuid): return bytes(self._call(self._char(uuid).ReadValue, dbus.Dictionary({}, signature="sv")))

    def _subscribe(self, uuid):
        """Ask BlueZ for this characteristic's messages. It ends by itself when we close the bus,
        unlike AcquireNotify, whose claim stays stuck if the link drops while it is held."""
        if self.ear is None:
            from gi.repository import Gio, GLib
            self.context = GLib.MainContext.new()       # our own, so any thread can use it
            self.context.push_thread_default()
            try:
                self.ear = Gio.DBusConnection.new_for_address_sync(
                    Gio.dbus_address_get_for_bus_sync(Gio.BusType.SYSTEM, None),
                    Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
                    | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
                self.ear.signal_subscribe("org.bluez", "org.freedesktop.DBus.Properties", "PropertiesChanged",
                                          self.c["fee3"], None, Gio.DBusSignalFlags.NONE, self._changed)
            finally: self.context.pop_thread_default()
        from gi.repository import Gio, GLib
        try:
            self.ear.call_sync("org.bluez", self.c[uuid], GATT, "StartNotify", None, None,
                               Gio.DBusCallFlags.NONE, 6000, None)
        except GLib.Error as e:
            stuck = " (Bluetooth needs a restart)" if "acquired" in e.message.lower() else ""
            raise WatchError(f"the watch's replies are not available{stuck}") from e

    def _changed(self, _bus, _sender, _path, _interface, _signal, params):
        value = params.unpack()[1].get("Value")
        if value: self.inbox.append(bytes(value))

    def listen(self):
        if not self.listening:
            self._subscribe("fee3")
            self.listening = True

    def prepare(self):
        """Do what the phone app does on connect. Alerts sent on a bare connection did not vibrate."""
        if self.prepared: return
        self.prepared = True
        for u in ("fee3", "2a19", "2a37", "fee1", "fea1"):
            if u in self.c:
                try: self._subscribe(u)
                except WatchError: pass      # messages still go out without replies
        self.set_time()
        time.sleep(1)

    def send(self, cmd, payload=b""):
        """Header byte 0x20 is the MOYOUNG-V2 variant, the one the watch uses in its replies."""
        n = len(payload) + 5
        if n > 255: raise WatchError("message too long")
        pkt = bytes([0xfe, 0xea, 0x20, n, cmd]) + payload
        ch = self._char("fee2")
        for i in range(0, n, 20):
            self._call(ch.WriteValue, dbus.ByteArray(pkt[i:i + 20]), dbus.Dictionary({"type": "command"}, signature="sv"))

    def query(self, cmd, payload=b"", timeout=4):
        """Send a command and return the payload of the matching reply."""
        self.listen(); self.inbox.clear(); self.send(cmd, payload)
        end, buf = time.monotonic() + timeout, b""
        while True:
            while self.context.iteration(False): pass
            if not self.inbox:
                if time.monotonic() > end: raise WatchError("no answer")
                time.sleep(0.02); continue
            v = self.inbox.pop(0)
            buf = v if v[:2] == b"\xfe\xea" else buf + v
            if len(buf) >= 5:
                n = ((buf[2] & 0x0f) << 8) | buf[3]
                if len(buf) >= n:
                    if buf[4] == cmd: return buf[5:n]
                    buf = b""

    # --- features
    def info(self):
        out = {}
        for k, h in U.items():
            try: v = self.read(h)
            except WatchError as e: out[k] = f"error: {e}"; continue
            if k == "battery": out[k] = v[0]
            elif k == "steps":
                out.update(zip(("steps", "distance_m", "calories"),
                               (int.from_bytes(v[i:i + 3], "little") for i in (0, 3, 6))) if len(v) >= 9 else {k: v.hex()}.items())
            else: out[k] = v.rstrip(b"\0").decode("utf-8", "replace")
        return out

    def find(self):
        self.prepare(); self.send(97)
        time.sleep(4)  # keep the link open while it vibrates

    def notify(self, title, text, buzz=True):
        """Goes to the watch's message list without a pop-up, so a vibrate can follow. Type 1 is SMS."""
        msg = (title.replace(":", ";")[:32] + ":" + text).encode()[:200].decode("utf-8", "ignore").encode()
        self.prepare(); self.send(65, b"\x01" + msg)
        time.sleep(1)
        if buzz: self.send(97); time.sleep(4)

    def set_time(self):
        """The watch counts in a fixed GMT+8, so encode local wall-clock time as if it were GMT+8."""
        self.send(49, struct.pack(">IB", calendar.timegm(time.localtime()) - 8 * 3600, 8))


    # name: (query command, set command, lowest, highest)
    SETTINGS = dict(goal=(38, 22, 500, 50000), face=(41, 25, 1, 30), raise_to_wake=(40, 24, 0, 1), clock_24h=(39, 23, 0, 1))

    def get(self, name):
        v = self.query(self.SETTINGS[name][0])
        return int.from_bytes(v[:4], "little") if name == "goal" else v[0]

    def settings(self): return {n: self.get(n) for n in self.SETTINGS}

    def set(self, name, value):
        """Write a setting, then read it back so success means the watch really changed."""
        _, cmd, lo, hi = self.SETTINGS[name]
        if not lo <= value <= hi: raise WatchError(f"{name} must be between {lo} and {hi}")
        self.send(cmd, struct.pack(">I", value) if name == "goal" else bytes([value]))
        time.sleep(0.5)
        now = self.get(name)
        if now != value: raise WatchError(f"watch kept {name} at {now}")
        return {name: now}

    def camera(self): self.prepare(); self.send(102); time.sleep(1)

    def home(self): self.prepare(); self.send(83); time.sleep(1)

    def heart_rate(self):
        try: bpm = self.query(109, b"\0", timeout=40)[0]
        finally: self.send(109, b"\xff")
        if bpm in (0, 255): raise WatchError("no reading: wear the watch snugly and stay still")
        return {"heart_rate_bpm": bpm}


if __name__ == "__main__":
    a = sys.argv[1:] or ["info"]
    try: w = Watch()
    except WatchError as e: sys.exit(str(e))
    with w:
        if a[0] == "info": print(w.info())
        elif a[0] == "find": w.find(); time.sleep(1); print("sent")
        elif a[0] == "notify": w.notify(a[1], a[2]); time.sleep(1); print("sent")
        elif a[0] == "time": w.set_time(); time.sleep(1); print("sent")
        elif a[0] == "probe":
            w.listen()
            for n, c in dict(goal=38, time_system=39, quick_view=40, watch_face=41, metric=42, language=43, dnd=0x81, alarms=33).items():
                try: print(n, w.query(c, timeout=3).hex(" "))
                except WatchError as e: print(n, "->", e)
        else: sys.exit("usage: watch.py info|probe|find|notify TITLE TEXT|time")
