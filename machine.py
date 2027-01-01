"""What this computer is: its system, processor, memory, graphics and disks — read
straight from Linux, never guessed.

Read-only and keyless: it looks at /etc, /proc and /sys and reports what it finds, and
changes nothing. No hostname or user name is included, so the report is safe to show.
"""
from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
from pathlib import Path

GIB = 2 ** 30


def _read(path) -> str:
    try:
        return Path(path).read_text()
    except OSError:
        return ""


def _field(text: str, key: str) -> str:
    """The value after 'Key:' in a colon-separated file like /proc/cpuinfo."""
    for line in text.splitlines():
        name, sep, value = line.partition(":")
        if sep and name.strip() == key:
            return value.strip()
    return ""


def _kib(info: str, key: str) -> int:
    parts = _field(info, key).split()
    return int(parts[0]) * 1024 if parts and parts[0].isdigit() else 0


def os_line() -> str:
    m = re.search(r'PRETTY_NAME="?([^"\n]+)', _read("/etc/os-release"))
    name = m.group(1).strip() if m else (platform.system() or "This computer")
    extra = ", ".join(p for p in (
        f"kernel {platform.release()}" if platform.release() else "", platform.machine()) if p)
    return name + (f" ({extra})" if extra else "")


def cpu_line() -> str:
    info = _read("/proc/cpuinfo")
    model = _field(info, "model name") or _field(info, "Model") or platform.processor()
    cores = sum(1 for line in info.splitlines() if line.startswith("processor")) or (os.cpu_count() or 0)
    if not model:
        return f"{cores} logical cores" if cores else ""
    return model + (f" ({cores} logical cores)" if cores else "")


def memory_line() -> str:
    info = _read("/proc/meminfo")
    total = _kib(info, "MemTotal")
    if not total:
        return ""
    avail = _kib(info, "MemAvailable")
    return f"{total / GIB:.1f} GiB total" + (f", {avail / GIB:.1f} GiB available" if avail else "")


def gpu_lines() -> list[str]:
    """Each graphics controller, named. Prefers lspci (full names); falls back to the
    kernel driver behind each screen when lspci isn't installed."""
    cards: list[str] = []
    if shutil.which("lspci"):
        try:
            out = subprocess.run(["lspci"], capture_output=True, text=True,
                                 timeout=3, stdin=subprocess.DEVNULL).stdout
            for line in out.splitlines():
                if re.search(r"VGA compatible controller|3D controller|Display controller", line):
                    cards.append(line.split(":", 2)[-1].strip())
        except (OSError, subprocess.SubprocessError):
            pass
    if not cards:
        for card in sorted(Path("/sys/class/drm").glob("card[0-9]")):
            try:
                cards.append(os.readlink(card / "device/driver").rsplit("/", 1)[-1] + " graphics")
            except OSError:
                pass
    return cards


def disk_lines() -> list[str]:
    """The root disk, and home too when it's a separate disk."""
    lines, devs = [], set()
    for label, path in (("/", "/"), ("home", str(Path.home()))):
        try:
            dev, use = os.stat(path).st_dev, shutil.disk_usage(path)
        except OSError:
            continue
        if dev in devs:                              # home is on the same disk as /
            continue
        devs.add(dev)
        pct = round(100 * use.used / use.total) if use.total else 0
        lines.append(f"Disk ({label}): {use.free / GIB:.1f} GiB free of "
                     f"{use.total / GIB:.1f} GiB ({pct}% used)")
    return lines


def report() -> str:
    """The whole report, skipping any part that can't be read."""
    parts = []
    for label, value in (("OS", os_line()), ("CPU", cpu_line()), ("Memory", memory_line())):
        if value:
            parts.append(f"{label}: {value}")
    parts += [f"GPU: {g}" for g in gpu_lines()]
    parts += disk_lines()
    if not parts:
        return "I couldn't read this machine's details."
    return "Here's what this machine reports, read from the system:\n" + "\n".join(parts)
