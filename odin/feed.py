"""The Claude feed: what Claude tells ODIN, and ODIN tells the owner on Discord.

Claude drops a file into <ODIN>/inbox named  update-<kind>-<anything>.md  (kind = claude, needs, report, guard, night, reminder;
no kind = claude). First line = the title, the rest = the details. ODIN's once-a-minute duty tick picks it up, posts it to the channel
routed for that kind (falls back to the DM), reads the title aloud, keeps the last items for "any updates" / the briefing, and moves
the file to inbox/processed.

The text is untrusted data. It is only ever posted and stored: it cannot run anything. A file that looks like it holds a password,
card or code is not posted at all (only the fact that it was withheld).
"""
from __future__ import annotations

import logging
import re
import time
from pathlib import Path
from typing import Callable

from .remote import SECRET_RE
from .store import JsonStore

log = logging.getLogger("odin.feed")

KINDS = ("claude", "needs", "report", "guard", "night", "reminder")
NAME_RE = re.compile(r"update-(?:(" + "|".join(KINDS) + r")-)?[\w.\-]+\.md", re.I)
KEEP = 30


class Feed:
    def __init__(self, data_dir: Path, clock: Callable[[], float] = time.time):
        self.store = JsonStore(Path(data_dir) / "claude_feed.json", {"items": []})
        self.clock = clock

    def sync_inbox(self, inbox: Path) -> list[dict]:
        """New update files -> records (oldest first). Each file is moved to inbox/processed, so nothing is posted twice."""
        out: list[dict] = []
        if not inbox.exists():
            return out
        for f in sorted(inbox.glob("update-*.md"), key=lambda p: p.stat().st_mtime):
            m = NAME_RE.fullmatch(f.name)
            if not m:
                continue
            kind = (m.group(1) or "claude").lower()
            try:
                raw = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            lines = [ln.rstrip() for ln in raw.splitlines()]
            while lines and not lines[0].strip():
                lines.pop(0)
            if not lines:
                title, body = "(empty update)", ""
            else:
                title = lines[0].lstrip("#- ").strip()[:140] or "(no title)"
                body = "\n".join(lines[1:]).strip()[:1500]
            if SECRET_RE.search(title + "\n" + body):
                log.warning("update %s looks like it holds a secret: withheld", f.name)
                title, body = "An update was withheld (it looked like it held a password, card or code)", ""
            rec = {"t": self.clock(), "kind": kind, "title": title, "body": body}
            out.append(rec)
            (inbox / "processed").mkdir(exist_ok=True)
            try:
                f.replace(inbox / "processed" / f"{int(rec['t'])}-{f.name}")
            except OSError:
                log.warning("could not move %s", f)
        if out:
            d = self.store.load()
            d["items"] = (d["items"] + out)[-KEEP:]
            self.store.save(d)
        return out

    def recent(self, n: int = 3, max_age_h: float | None = None) -> list[dict]:
        items = self.store.load()["items"]
        if max_age_h is not None:
            cut = self.clock() - max_age_h * 3600
            items = [r for r in items if r["t"] >= cut]
        return items[-n:][::-1]                            # newest first

    @staticmethod
    def discord_text(rec: dict) -> str:
        head = {"needs": "NEEDS YOU", "report": "REPORT", "guard": "GUARD", "night": "NIGHT WATCH", "reminder": "REMINDER"}.get(rec["kind"], "Claude update")
        return f"**{head}: {rec['title']}**" + (f"\n{rec['body']}" if rec["body"] else "")
