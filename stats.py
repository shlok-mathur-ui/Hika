"""Live numbers for the home page, read straight from Linux. None = unknown."""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

_lock = threading.Lock()
_before: dict = {}
_latest: dict = {}


def _read(path) -> str:
    try:
        return Path(path).read_text().strip()
    except OSError:
        return ""


def _cpu() -> tuple[int, int]:
    numbers = [int(n) for n in _read("/proc/stat").partition("\n")[0].split()[1:9]]
    return sum(numbers), (numbers[3] + numbers[4] if numbers else 0)


def _gpu(now: float) -> int | None:
    for card in sorted(Path("/sys/class/drm").glob("card[0-9]")):
        if busy := _read(card / "device/gpu_busy_percent"):        # AMD
            return int(busy)
        if asleep := _read(card / "gt/gt0/rc6_residency_ms"):      # Intel: time asleep
            then = _before.get("gpu")
            _before["gpu"] = (now, int(asleep))
            if not then or now <= then[0]:
                return None
            share = (int(asleep) - then[1]) / ((now - then[0]) * 1000)
            return round(100 * min(1, max(0, 1 - share)))
    if shutil.which("nvidia-smi"):
        try:
            out = subprocess.run(
                ["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=2).stdout
            return int(out.split()[0])
        except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
            pass
    return None


def _network(now: float) -> dict:
    """Bytes a second down and up, and all received since the computer started."""
    down = up = 0
    for row in _read("/proc/net/dev").splitlines()[2:]:
        name, _, numbers = row.partition(":")
        # Only real network cards, or a VPN's traffic would count twice.
        if Path("/sys/class/net", name.strip(), "device").exists():
            numbers = numbers.split()
            down, up = down + int(numbers[0]), up + int(numbers[8])
    then = _before.get("network")
    _before["network"] = (now, down, up)
    if not then or now <= then[0]:
        return {"down": None, "up": None, "received": down}
    gone = now - then[0]
    return {"down": max(0, round((down - then[1]) / gone)), "up": max(0, round((up - then[2]) / gone)),
            "received": down}


NAMES = {"brave": "Brave", "claude": "Claude Code", "claude-desktop": "Claude", "gnome-shell": "Ubuntu desktop",
         "xwayland": "Ubuntu desktop", "code": "VS Code", "discord": "Discord", "firefox": "Firefox",
         "chrome": "Chrome", "nautilus": "Files", "webkitwebprocess": "Web view", "robloxstudiobeta": "Roblox Studio", "soffice.bin": "LibreOffice"}


def _app_name(folder: Path) -> str:
    try:
        program = os.readlink(folder / "exe").removesuffix(" (deleted)").rsplit("/", 1)[-1]
    except OSError:
        program = _read(folder / "comm")
    command = _read(folder / "cmdline")
    if program.startswith("python") and str(Path(__file__).parent) in command:
        return "Hika"
    if program.lower().startswith("wine"):         # a Windows program
        program = command.split("\0")[0].replace("\\", "/").rsplit("/", 1)[-1]
    program = program.removesuffix(".exe")
    return NAMES.get(program.lower(), program[:1].upper() + program[1:])


def busy_apps(count: int = 5) -> list[list]:
    """[name, MB of memory] of the biggest programs, their parts added together."""
    with _lock:
        now = time.monotonic()
        if "apps" in _before and now - _before["apps"][0] < 9:
            return _before["apps"][1]
        sizes: dict[str, int] = {}
        for folder in Path("/proc").glob("[0-9]*"):
            # Only memory a program keeps to itself; shared parts would count many times.
            own = _read(folder / "status").partition("RssAnon:")[2].split()
            if own and int(own[0]) > 5000:
                name = _app_name(folder)
                sizes[name] = sizes.get(name, 0) + int(own[0])
        top = sorted(sizes.items(), key=lambda item: -item[1])[:count]
        _before["apps"] = (now, [[name, round(size / 1024)] for name, size in top if name])
        return _before["apps"][1]


def read() -> dict:
    with _lock:
        now = time.monotonic()
        if _latest and now - _latest["at"] < 0.9:
            return _latest
        total, idle = _cpu()
        then = _before.get("cpu")
        _before["cpu"] = (total, idle)
        cpu = (round(100 * (1 - (idle - then[1]) / (total - then[0])))
               if then and total > then[0] else None)
        memory = {line.split(":")[0]: int(line.split()[1])
                  for line in _read("/proc/meminfo").splitlines()}
        size = memory.get("MemTotal", 0)
        used = size - memory.get("MemAvailable", 0)
        disk = shutil.disk_usage(Path.home())
        battery = next(iter(sorted(Path("/sys/class/power_supply").glob("BAT*"))), None)
        level = _read(battery / "capacity") if battery else ""
        _latest.clear()
        _latest.update(
            at=now, cpu=cpu, gpu=_gpu(now),
            memory=round(100 * used / size) if size else None,
            memory_text=f"{used / 2**20:.1f} of {size / 2**20:.1f} GB",
            disk=round(100 * disk.used / disk.total),
            disk_text=f"{disk.free / 1e9:.0f} GB free",
            battery=int(level) if level else None,
            battery_text=_read(battery / "status") if battery else "",
            **_network(now))
        return _latest
