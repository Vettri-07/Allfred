"""Keeps one app (Dia) open at set times, so Claude's scheduled browser tasks always find it running.

Only ever *starts* the app, and only when it is not already running. It never closes, clicks or types anything.
Settings live in config.toml under [keepalive]. The clock, the 'is it running' check and the launch are
injected, so the timing logic can be tested without Windows.
"""
from __future__ import annotations

import logging
import os
import subprocess
from datetime import datetime, timedelta
from typing import Callable

log = logging.getLogger("odin.launcher")


def parse_times(items) -> list[tuple[int, int]]:
    """["11:37", "14:13"] -> [(11, 37), (14, 13)]. Bad entries are skipped, never fatal."""
    out: list[tuple[int, int]] = []
    for s in items or []:
        try:
            h, m = str(s).strip().split(":")
            h, m = int(h), int(m)
            if 0 <= h < 24 and 0 <= m < 60:
                out.append((h, m))
        except ValueError:
            log.warning("keepalive: ignoring bad time %r (use HH:MM, 24-hour)", s)
    return sorted(set(out))


class KeepAlive:
    def __init__(self, cfg: dict, is_running: Callable[[], bool], launch: Callable[[], None],
                 clock: Callable[[], datetime] = datetime.now):
        k = cfg.get("keepalive", {})
        self.enabled = bool(k.get("enabled", False))
        self.on_start = bool(k.get("on_start", True))
        self.times = parse_times(k.get("times", []))
        self.grace = timedelta(minutes=float(k.get("grace_min", 10)))   # laptop was asleep at the time: still fire this late
        self.is_running, self.launch, self.clock = is_running, launch, clock
        self._fired: set[tuple[str, int, int]] = set()   # (date, hour, minute) already handled
        self._started = False

    def due(self) -> str | None:
        """Call once a minute. Returns why it should launch now ('start' / 'HH:MM'), or None. Marks it handled."""
        if not self.enabled:
            return None
        now = self.clock()
        if self.on_start and not self._started:
            self._started = True
            return "start"
        today = now.date().isoformat()
        for h, m in self.times:
            key = (today, h, m)
            if key in self._fired:
                continue
            at = now.replace(hour=h, minute=m, second=0, microsecond=0)
            if at <= now <= at + self.grace:
                self._fired.add(key)
                return f"{h:02d}:{m:02d}"
        return None

    def tick(self) -> str | None:
        """due() plus the launch. Returns a short log line when it did or skipped something, else None."""
        why = self.due()
        if why is None:
            return None
        try:
            if self.is_running():
                return f"keepalive ({why}): already running, left alone"
            self.launch()
            return f"keepalive ({why}): started it"
        except Exception as e:  # noqa: BLE001
            return f"keepalive ({why}): could not start it: {e}"


def make_is_running(exe_names: set[str]) -> Callable[[], bool]:
    """True if any process has one of these exe names (lower-case, e.g. {'dia.exe'})."""
    def running() -> bool:
        import psutil
        for p in psutil.process_iter(["name"]):
            if (p.info.get("name") or "").lower() in exe_names:
                return True
        return False
    return running


def make_launch(path: str) -> Callable[[], None]:
    """Start the app from its path (Store apps like Dia open from their alias). Detached; nothing is passed to it."""
    def launch() -> None:
        if not path or not os.path.exists(path):
            raise FileNotFoundError(path or "no path set")
        subprocess.Popen([path], close_fds=True)
    return launch
