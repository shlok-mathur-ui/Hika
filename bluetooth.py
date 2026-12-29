"""Paired Bluetooth devices, their battery, and connecting them (Linux, BlueZ)."""
from __future__ import annotations

BUS = "org.bluez"


def _call(path, interface, method, reply_ms):
    from gi.repository import Gio
    bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    return bus.call_sync(BUS, path, interface, method, None, None,
                         Gio.DBusCallFlags.NO_AUTO_START, reply_ms, None).unpack()


def devices() -> list[dict]:
    """Paired devices, connected ones first. Empty when Bluetooth is missing."""
    try:
        things = _call("/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects", 1500)[0]
    except Exception:      # no Bluetooth service, or no GTK libraries
        return []
    found = []
    for path, parts in things.items():
        device = parts.get("org.bluez.Device1")
        if device and device.get("Paired"):
            found.append({
                "path": path, "name": str(device.get("Alias") or "Bluetooth device"),
                "icon": str(device.get("Icon") or "bluetooth"),
                "connected": bool(device.get("Connected")),
                "battery": parts.get("org.bluez.Battery1", {}).get("Percentage")})
    return sorted(found, key=lambda d: (not d["connected"], d["name"].lower()))


def connect(path: str, on: bool) -> bool:
    """Connect or disconnect. Can take several seconds, so use a thread."""
    try:
        _call(path, "org.bluez.Device1", "Connect" if on else "Disconnect", 20_000)
        return True
    except Exception:
        return False
