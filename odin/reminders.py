"""Reminders and the deadline guard. They survive a restart, unlike the in-memory timers.

A reminder fires once when it is due. A deadline warns ahead (3 days, 1 day, 3 hours, 1 hour), at the moment, and
nags twice when late, until the owner says it is done. Times are local, naive datetimes.
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from .store import JsonStore

MARKS = (72, 24, 3, 1, 0, -2, -6)      # hours before the due time (negative = hours late)
DEFAULT_HOUR = 9                       # a date with no time means 9 AM

_NUMS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
         "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30, "forty five": 45, "forty": 40, "sixty": 60}
_N = r"(\d+(?:\.\d+)?|forty five|a|an|one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty|forty|sixty)"
_REL = re.compile(r"\b(?:in|after)\s+" + _N + r"\s*(minutes?|mins?|hours?|hrs?|days?|weeks?)\b", re.I)
_HALF = re.compile(r"\b(?:in|after)\s+half an? hour\b", re.I)
_WD = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]
_DAYPART = {"morning": 9, "afternoon": 15, "evening": 18, "tonight": 20, "night": 21, "noon": 12, "midday": 12, "midnight": 0}
_CLOCK = re.compile(r"\b(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)(?![a-z])|\bat\s+(\d{1,2})(?::(\d{2}))?\b|\b(\d{1,2}):(\d{2})\b", re.I)


def _num(raw: str) -> float:
    raw = raw.lower()
    return float(raw) if re.fullmatch(r"\d+(\.\d+)?", raw) else float(_NUMS.get(raw, 0))


def find_when(text: str, now: datetime) -> tuple[datetime | None, str]:
    """Find a date/time phrase in `text`. Returns (when, text with that phrase removed). (None, text) if none."""
    t = " " + text + " "
    m = _HALF.search(t)
    if m:
        return now + timedelta(minutes=30), _tidy(t[:m.start()] + " " + t[m.end():])
    m = _REL.search(t)
    if m:
        n, unit = _num(m.group(1)), m.group(2).lower()
        if n <= 0:
            return None, text
        delta = (timedelta(minutes=n) if unit.startswith("min") else timedelta(hours=n) if unit.startswith(("hour", "hr"))
                 else timedelta(days=n) if unit.startswith("day") else timedelta(weeks=n))
        return now + delta, _tidy(t[:m.start()] + " " + t[m.end():])

    day: datetime | None = None
    hour: int | None = None
    minute = 0
    spans: list[tuple[int, int]] = []

    m = re.search(r"\b(day after tomorrow)\b", t, re.I)
    if m:
        day, spans = now + timedelta(days=2), spans + [m.span()]
    if day is None:
        m = re.search(r"\b(tomorrow|today|tonight)\b", t, re.I)
        if m:
            w = m.group(1).lower()
            day = now + timedelta(days=1) if w == "tomorrow" else now
            if w == "tonight":
                hour = 20
            spans.append(m.span())
    if day is None:
        m = re.search(r"\b(?:on |by |this |next |coming )*(" + "|".join(_WD) + r")\b", t, re.I)
        if m:
            target = _WD.index(m.group(1).lower())
            ahead = (target - now.weekday()) % 7
            if ahead == 0 and "next" in m.group(0).lower():
                ahead = 7
            day = now + timedelta(days=ahead)
            spans.append(m.span())
    if day is None:
        m = re.search(r"\b(?:on |by )?(?:the )?(\d{1,2})(?:st|nd|rd|th)?(?: of)?\s+(" + "|".join(_MONTHS) + r")\b", t, re.I) \
            or re.search(r"\b(?:on |by )?(" + "|".join(_MONTHS) + r")\s+(\d{1,2})(?:st|nd|rd|th)?\b", t, re.I)
        if m:
            a, b = m.group(1), m.group(2)
            d, mon = (int(a), b) if a.isdigit() else (int(b), a)
            try:
                cand = datetime(now.year, _MONTHS.index(mon.lower()) + 1, d)
                if cand.date() < now.date():
                    cand = cand.replace(year=now.year + 1)
                day = cand
                spans.append(m.span())
            except ValueError:
                pass

    m = _CLOCK.search(t)
    if m:
        if m.group(3):
            h, mi, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3).lower().replace(".", "")
            if 1 <= h <= 12 and mi < 60:
                hour, minute = (h % 12) + (12 if ap == "pm" else 0), mi
                spans.append(m.span())
        elif m.group(4):
            h, mi = int(m.group(4)), int(m.group(5) or 0)
            if 0 <= h <= 23 and mi < 60:
                hour, minute = h, mi
                spans.append(m.span())
        else:
            h, mi = int(m.group(6)), int(m.group(7))
            if 0 <= h <= 23 and mi < 60:
                hour, minute = h, mi
                spans.append(m.span())
    if hour is None:
        m = re.search(r"\b(?:in the |this |at )?(morning|afternoon|evening|noon|midday|midnight|tonight)\b", t, re.I)
        if m and (day is not None or m.group(1).lower() in ("noon", "midday", "midnight", "tonight")):
            hour = _DAYPART[m.group(1).lower()]
            spans.append(m.span())

    if day is None and hour is None:
        return None, text
    base = day if day is not None else now
    when = base.replace(hour=DEFAULT_HOUR if hour is None else hour, minute=minute if hour is not None else 0, second=0, microsecond=0)
    if day is None and when <= now:                 # a bare clock time that has passed means tomorrow
        when += timedelta(days=1)
    for a, b in sorted(spans, reverse=True):
        t = t[:a] + " " + t[b:]
    return when, _tidy(t)


def _tidy(t: str) -> str:
    t = re.sub(r"\b(?:remind me|to|that|about|on|at|by|for|due|is due|the deadline is|deadline|add a)\b(?=\s*$)", "", t.strip(), flags=re.I).strip()
    t = re.sub(r"^(?:to|that|about|on|at|by|for)\s+", "", t.strip(), flags=re.I)
    return " ".join(t.strip(" ,.:;-").split())


def nice_when(due: datetime, now: datetime) -> str:
    clock = due.strftime("%I:%M %p").lstrip("0").replace(":00", "")
    d = (due.date() - now.date()).days
    if d == 0:
        return f"today at {clock}"
    if d == 1:
        return f"tomorrow at {clock}"
    if 1 < d < 7:
        return f"{due:%A} at {clock}"
    return f"{due:%A the} {due.day} of {due:%B} at {clock}"


class Reminders:
    def __init__(self, path: Path, clock: Callable[[], datetime] = datetime.now):
        self.store = JsonStore(path, {"next_id": 1, "items": []})
        self.clock = clock
        self.last_id: int | None = None        # the one ODIN spoke of last: "snooze that", "that is done"

    # ---- editing
    def add(self, text: str, due: datetime, kind: str = "reminder") -> dict:
        d = self.store.load()
        rec = {"id": d["next_id"], "text": text.strip(), "due": due.timestamp(), "kind": kind, "status": "open",
               "created": self.clock().timestamp(), "warned": [], "quiet_until": 0.0}
        d["next_id"] += 1
        d["items"].append(rec)
        self.store.save(d)
        self.last_id = rec["id"]
        return rec

    def _update(self, rid: int, **kw) -> dict | None:
        d = self.store.load()
        for r in d["items"]:
            if r["id"] == rid:
                r.update(kw)
                self.store.save(d)
                return r
        return None

    def done(self, rid: int | None = None) -> dict | None:
        rid = rid or self.last_id
        return self._update(rid, status="done") if rid else None

    def snooze(self, seconds: int, rid: int | None = None) -> dict | None:
        rid = rid or self.last_id
        if not rid:
            return None
        now = self.clock().timestamp()
        d = self.store.load()
        for r in d["items"]:
            if r["id"] == rid and r["status"] == "open":
                if r["kind"] == "deadline":
                    r["quiet_until"] = now + seconds
                else:
                    r["due"], r["warned"] = now + seconds, []
                self.store.save(d)
                return r
        return None

    # ---- reading
    def open_items(self) -> list[dict]:
        return sorted((r for r in self.store.load()["items"] if r["status"] == "open"), key=lambda r: r["due"])

    def describe(self, r: dict) -> str:
        now = self.clock()
        due = datetime.fromtimestamp(r["due"])
        if due < now:
            return f"{r['text']}, it was due {nice_when(due, now)}"
        return f"{r['text']}, {nice_when(due, now)}"

    def tick(self) -> list[tuple[dict, str]]:
        """Everything that should be announced right now -> [(record, 'warn'|'due'|'late')]. Marks each as announced."""
        now = self.clock().timestamp()
        d = self.store.load()
        out: list[tuple[dict, str]] = []
        changed = False
        for r in d["items"]:
            if r["status"] != "open" or now < r.get("quiet_until", 0):
                continue
            hrs_left = (r["due"] - now) / 3600
            if r["kind"] == "reminder":
                if hrs_left <= 0 and 0 not in r["warned"]:
                    r["warned"] = [0]
                    out.append((r, "due"))
                    changed = True
                continue
            reached = [m for m in MARKS if hrs_left <= m and m not in r["warned"]]
            if not reached:
                continue
            latest = min(reached)                        # the most urgent mark reached; the older ones are skipped, not spoken
            r["warned"] = sorted(set(r["warned"]) | set(reached))
            out.append((r, "late" if latest < 0 else "due" if latest == 0 else "warn"))
            changed = True
        if changed:
            self.store.save(d)
            if out:
                self.last_id = out[-1][0]["id"]
        return out

    def announce_text(self, r: dict, kind: str, user: str) -> str:
        now = self.clock()
        due = datetime.fromtimestamp(r["due"])
        if r["kind"] == "reminder":
            return f"{user}. You asked me to remind you: {r['text']}."
        if kind == "late":
            return f"{user}. {r['text']} is overdue. It was due {nice_when(due, now)}. Do not ignore this."
        if kind == "due":
            return f"{user}. The deadline has come: {r['text']}."
        left = (due - now).total_seconds() / 3600
        span = f"{round(left / 24)} days" if left >= 36 else f"{round(left)} hours" if left >= 1.5 else "about an hour"
        return f"{user}. {r['text']} falls due in {span}, {nice_when(due, now)}."
