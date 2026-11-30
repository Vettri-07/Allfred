"""PC upkeep: the idle-app closer, the guard, and wellbeing nudges. Pure logic with injected inputs, so it is testable.

IdleTracker  - an app the owner has not touched for `idle_hours` (default 5) is a candidate to close and free RAM.
               mode = "log" (default): only writes what it WOULD close. mode = "close": sends WM_CLOSE (never a kill),
               so an app with unsaved work asks the owner to save. Switching to "close" in config.toml is the owner's approval.
               It skips protected apps, anything busy (CPU), anything whose title says it is working, and it does not
               count time while the PC was asleep.
Guard        - watches the machine (disk, RAM, battery, Ollama, Windows Defender). Alert only; it changes nothing.
Wellbeing    - water, eyes, a stand-up break, and a late-night word. Only while the owner is at the keyboard. Snoozable.
"""
from __future__ import annotations

import logging
import os
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

log = logging.getLogger("odin.upkeep")

PROTECTED_DEFAULT = {
    "explorer", "python", "pythonw", "ollama", "claude", "powershell", "pwsh", "cmd", "windowsterminal", "wt", "conhost",
    "code", "devenv", "pycharm64", "applicationframehost", "textinputhost", "searchhost", "startmenuexperiencehost",
    "shellexperiencehost", "systemsettings", "taskmgr", "msedgewebview2", "ctfmon", "dwm", "sihost",
}
PROTECTED_PATH_PARTS = ("\\steamapps\\", "\\epic games\\", "\\riot games\\", "\\ubisoft", "\\games\\", "\\xboxgames\\",
                        "\\electronic arts\\", "\\ea games\\", "\\origin games\\")
BUSY_WORDS = ("render", "rendering", "export", "exporting", "download", "downloading", "install", "installing", "updating",
              "setup", "compil", "building", "uploading", "recording", "not responding", "saving")


def exe_name(path: str) -> str:
    return os.path.splitext(os.path.basename(path or ""))[0].lower()


class IdleTracker:
    def __init__(self, idle_hours: float = 5.0, protected=(), tick_s: float = 60.0, max_per_sweep: int = 3, protected_paths=()):
        self.idle_s = float(idle_hours) * 3600
        self.protected = PROTECTED_DEFAULT | {p.lower().removesuffix(".exe") for p in protected}
        self.protected_paths = tuple(PROTECTED_PATH_PARTS) + tuple(str(x).lower() for x in protected_paths)
        self.tick_s = tick_s
        self.max_per_sweep = max_per_sweep
        self.idle: dict[str, float] = {}         # exe path -> seconds unused
        self.info: dict[str, dict] = {}          # exe path -> {name, hwnds, pids, titles}
        self._last = 0.0
        self._logged: set = set()                # log mode writes each idle app once, not every sweep

    def observe(self, windows: list[dict], fg_hwnd: int, now: float, own: set[int] = frozenset()) -> None:
        dt = now - self._last if self._last else 0.0
        self._last = now
        if dt > 3 * self.tick_s:                 # the PC slept or ODIN was paused: that time is not idle time
            dt = 0.0
        groups: dict[str, dict] = {}
        for w in windows:
            exe = (w.get("exe") or "").lower()
            if not exe or w.get("pid") in own:
                continue
            g = groups.setdefault(exe, {"name": exe_name(exe), "hwnds": [], "pids": set(), "titles": []})
            g["hwnds"].append(w["hwnd"])
            g["pids"].add(w["pid"])
            g["titles"].append(w.get("title", ""))
        for exe in list(self.idle):
            if exe not in groups:
                del self.idle[exe]               # it closed: forget it
        for exe, g in groups.items():
            if fg_hwnd in g["hwnds"]:
                self.idle[exe] = 0.0
            else:
                self.idle[exe] = self.idle.get(exe, 0.0) + dt
        self.info = groups
        active = {e for e, s in self.idle.items() if s >= self.idle_s}           # an app that was used again may be logged afresh later
        self._logged = {k for k in self._logged if (k[1] if isinstance(k, tuple) else k) in active}

    def _path_protected(self, exe: str) -> bool:
        e = exe.lower()
        return any(part in e for part in self.protected_paths)

    def candidates(self) -> list[dict]:
        out = []
        for exe, secs in self.idle.items():
            g = self.info.get(exe)
            if not g or secs < self.idle_s:
                continue
            if g["name"] in self.protected or self._path_protected(exe):
                continue
            if exe.startswith(os.environ.get("WINDIR", "C:\\Windows").lower()):
                continue
            if any(b in t.lower() for t in g["titles"] for b in BUSY_WORDS):
                continue
            out.append({"exe": exe, "name": g["name"], "hours": secs / 3600, "hwnds": list(g["hwnds"]), "pids": set(g["pids"]), "title": g["titles"][0]})
        return sorted(out, key=lambda c: -c["hours"])

    def ranking(self, n: int = 5, min_hours: float = 1.0) -> list[tuple[str, float]]:
        """The longest-idle apps that are not protected: [(name, hours)]. For 'which apps are idle'."""
        out = []
        for exe, secs in self.idle.items():
            g = self.info.get(exe)
            if g and g["name"] not in self.protected and not self._path_protected(exe) and secs >= min_hours * 3600 and not exe.startswith(os.environ.get("WINDIR", "C:\\Windows").lower()):
                out.append((g["name"], secs / 3600))
        return sorted(out, key=lambda x: -x[1])[:n]

    def sweep(self, mode: str, busy: Callable[[set[int]], bool], close: Callable[[list[int]], int], log_line: Callable[[str], None]) -> list[str]:
        """Returns the names closed (mode 'close'). In mode 'log' it only writes lines."""
        done: list[str] = []
        for c in self.candidates():
            if busy(c["pids"]):
                if ("skip", c["exe"]) not in self._logged:
                    self._logged.add(("skip", c["exe"]))
                    log_line(f"SKIP {c['name']} idle {c['hours']:.1f} h but busy (CPU)")
                continue
            if mode != "close":
                if c["exe"] not in self._logged:
                    self._logged.add(c["exe"])
                    log_line(f"WOULD CLOSE {c['name']} idle {c['hours']:.1f} h  [{c['title'][:50]}]")
                continue
            if len(done) >= self.max_per_sweep:
                break
            close(c["hwnds"])
            log_line(f"CLOSED {c['name']} idle {c['hours']:.1f} h  [{c['title'][:50]}]")
            self.idle[c["exe"]] = 0.0            # give it a fresh clock in case it asked to save and stayed open
            done.append(c["name"])
        return done


class Guard:
    """probes: name -> callable returning a list of alert strings. An alert repeats at most every `cooldown_h` hours."""

    def __init__(self, probes: dict[str, Callable[[], list[str]]], cooldown_h: float = 6.0):
        self.probes = probes
        self.cooldown = cooldown_h * 3600
        self.seen: dict[str, float] = {}
        self.history: list[tuple[float, str]] = []

    def check(self, now: float) -> list[str]:
        fresh: list[str] = []
        for name, fn in self.probes.items():
            try:
                alerts = fn()
            except Exception:  # noqa: BLE001
                log.exception("guard probe %s failed", name)
                continue
            for a in alerts:
                if now - self.seen.get(a, -1e12) >= self.cooldown:
                    self.seen[a] = now
                    fresh.append(a)
                    self.history.append((now, a))
        return fresh


def disk_probe(min_free_pct: float = 10.0) -> list[str]:
    import psutil
    out = []
    for d in psutil.disk_partitions(all=False):
        if "fixed" not in (d.opts or "").lower():
            continue
        try:
            u = psutil.disk_usage(d.mountpoint)
        except OSError:
            continue
        free = 100 - u.percent
        if free < min_free_pct:
            out.append(f"Drive {d.mountpoint.rstrip(chr(92))} has only {free:.0f} percent free")
    return out


def make_ram_probe(limit_pct: float = 92.0, strikes: int = 3) -> Callable[[], list[str]]:
    state = {"n": 0}

    def probe() -> list[str]:
        import psutil
        p = psutil.virtual_memory().percent
        state["n"] = state["n"] + 1 if p >= limit_pct else 0
        return [f"Memory has stayed above {limit_pct:.0f} percent"] if state["n"] >= strikes else []
    return probe


def battery_probe(low_pct: float = 15.0) -> list[str]:
    import psutil
    b = psutil.sensors_battery()
    if b and not b.power_plugged and b.percent <= low_pct:
        return [f"Battery is at {b.percent:.0f} percent and not charging"]
    return []


def throttled(fn: Callable[[], list[str]], every_s: float) -> Callable[[], list[str]]:
    """Run a slow probe at most once per `every_s` seconds; in between it reports nothing."""
    st = {"t": -1e12}

    def probe() -> list[str]:
        now = time.time()
        if now - st["t"] < every_s:
            return []
        st["t"] = now
        return fn()
    return probe


def defender_probe() -> list[str]:
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", "(Get-MpComputerStatus).RealTimeProtectionEnabled"],
                           capture_output=True, text=True, timeout=10, creationflags=0x08000000)
        if r.stdout.strip().lower() == "false":
            return ["Windows Defender real-time protection is off"]
    except Exception:  # noqa: BLE001
        pass
    return []


class Wellbeing:
    """tick() returns a lines.py key ('water', 'eyes', 'stand', 'late') or None. Counts only time at the keyboard."""

    def __init__(self, cfg: dict | None = None, clock: Callable[[], datetime] = datetime.now):
        c = (cfg or {}).get("wellbeing", {})
        self.enabled = bool(c.get("enabled", True))
        self.water_s = float(c.get("water_min", 120)) * 60
        self.eyes_s = float(c.get("eyes_min", 60)) * 60
        self.stand_s = float(c.get("stand_min", 90)) * 60
        self.late_hour = int(c.get("late_hour", 1))
        self.gap_s = float(c.get("min_gap_min", 20)) * 60
        self.clock = clock
        self.snooze_until = 0.0
        self.water = self.eyes = self.stand = 0.0
        self.last_nudge = -1e12
        self.late_done: str = ""
        self._last = 0.0

    def snooze(self, minutes: float) -> None:
        self.snooze_until = self.clock().timestamp() + minutes * 60

    def tick(self, user_idle_s: float) -> str | None:
        now = self.clock()
        t = now.timestamp()
        dt = t - self._last if self._last else 0.0
        self._last = t
        if dt > 300:
            dt = 0.0
        if user_idle_s >= 300:                    # he stepped away: that was a break, the continuous clock restarts
            self.stand = self.eyes = 0.0
        if user_idle_s < 120:                     # at the keyboard
            self.water += dt
            self.eyes += dt
            self.stand += dt
        if not self.enabled or t < self.snooze_until or user_idle_s >= 120 or t - self.last_nudge < self.gap_s:
            return None
        key = None
        if now.hour in range(self.late_hour, 5) and self.late_done != f"{now:%Y-%m-%d}":
            self.late_done, key = f"{now:%Y-%m-%d}", "late"
        elif self.stand >= self.stand_s:
            self.stand = self.eyes = 0.0
            key = "stand"
        elif self.eyes >= self.eyes_s:
            self.eyes = 0.0
            key = "eyes"
        elif self.water >= self.water_s:
            self.water = 0.0
            key = "water"
        if key:
            self.last_nudge = t
        return key


def make_busy_check(cpu_pct: float = 8.0) -> Callable[[set[int]], bool]:
    """True if the app (its processes and children) used more than cpu_pct of one core in a short sample."""
    def busy(pids: set[int]) -> bool:
        import psutil
        procs = []
        for pid in pids:
            try:
                p = psutil.Process(pid)
                procs.append(p)
                procs += p.children(recursive=True)
            except psutil.Error:
                continue
        for p in procs:
            try:
                p.cpu_percent(None)
            except psutil.Error:
                pass
        time.sleep(0.4)
        total = 0.0
        for p in procs:
            try:
                total += p.cpu_percent(None)
            except psutil.Error:
                pass
        return total > cpu_pct
    return busy


def idle_log_writer(path: Path) -> Callable[[str], None]:
    def write(line: str) -> None:
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write(f"{datetime.now():%Y-%m-%d %H:%M}  {line}\n")
        except OSError:
            log.exception("idle log")
    return write
