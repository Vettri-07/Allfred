"""Phone ping through ntfy.sh (free, no account). OFF until config.toml has [ping] enabled = true and a topic.

The topic is the only secret: anyone who knows it can read the pings, so use a long random one
(python tools/ping_setup.py makes one). Messages are short and carry no personal data, no file paths, no secrets.
Quiet hours hold back everything except urgent pings. At most `max_per_hour` go out.
"""
from __future__ import annotations

import logging
import re
import secrets
import time
import urllib.request
from datetime import datetime
from typing import Callable

log = logging.getLogger("odin.ping")

TOPIC_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


def make_topic() -> str:
    return "odin-" + secrets.token_urlsafe(18).replace("=", "")


def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


class Pinger:
    def __init__(self, cfg: dict, opener: Callable | None = None, clock: Callable[[], datetime] = datetime.now):
        p = cfg.get("ping", {})
        self.enabled_cfg = bool(p.get("enabled", False))
        self.topic = (p.get("topic") or "").strip()
        self.server = (p.get("server") or "https://ntfy.sh").rstrip("/")
        self.quiet = (p.get("quiet_start", "23:00"), p.get("quiet_end", "07:00"))
        self.max_per_hour = int(p.get("max_per_hour", 6))
        self.opener = opener or urllib.request.urlopen
        self.clock = clock
        self.sent: list[float] = []

    @property
    def enabled(self) -> bool:
        return self.enabled_cfg and bool(TOPIC_RE.match(self.topic)) and self.server.startswith("https://")

    def in_quiet_hours(self) -> bool:
        try:
            now = self.clock()
            cur, a, b = now.hour * 60 + now.minute, _minutes(self.quiet[0]), _minutes(self.quiet[1])
        except (ValueError, TypeError):
            return False
        return (a <= cur or cur < b) if a > b else (a <= cur < b)

    def send(self, title: str, message: str = "", urgent: bool = False) -> tuple[bool, str]:
        """-> (sent, reason). Never raises."""
        if not self.enabled:
            return False, "ping is off or not configured"
        if self.in_quiet_hours() and not urgent:
            return False, "quiet hours"
        now = time.time()
        self.sent = [t for t in self.sent if now - t < 3600]
        if len(self.sent) >= self.max_per_hour:
            return False, "hourly limit"
        title = " ".join(title.split())[:60] or "ODIN"
        message = " ".join(message.split())[:140]
        try:
            req = urllib.request.Request(
                f"{self.server}/{self.topic}", data=(message or title).encode("utf-8"), method="POST",
                headers={"Title": title.encode("ascii", "ignore").decode() or "ODIN", "Priority": "5" if urgent else "3", "Tags": "eye"})
            with self.opener(req, timeout=8) as r:
                ok = 200 <= getattr(r, "status", 200) < 300
        except Exception as e:  # noqa: BLE001
            log.warning("ping failed: %s", type(e).__name__)
            return False, f"failed: {type(e).__name__}"
        if ok:
            self.sent.append(now)
        return ok, "sent" if ok else "server refused"
