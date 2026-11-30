"""Approval tiers: how much the owner must say before ODIN acts.

  free       read-only or easily undone: ODIN just does it.
  ask_once   changes something (forget a note, close an idle app, send, download, delete): he must hear "yes" from the owner.
  ask_twice  money, passwords, trades: two separate yes answers (the owner's rule: never pay without asking twice).
  never      ODIN refuses and tells the owner to do it himself.

Only the owner's own spoken or typed words can approve. Nothing read from a web page, file or message ever can.
An action ODIN does not know is treated as ask_once, so a new feature is never silently free.
"""
from __future__ import annotations

import re
import time
from typing import Any, Callable

FREE, ASK_ONCE, ASK_TWICE, NEVER = "free", "ask_once", "ask_twice", "never"

DEFAULT_TIERS: dict[str, list[str]] = {
    FREE: ["chat", "greet", "help", "time", "date", "system_status", "math", "convert", "lookup", "study", "learn_folder",
           "open_app", "open_site", "open_folder", "find_files", "open_last", "web_search", "note", "read_notes",
           "timer", "volume", "media", "patrol", "end_chat", "quit", "close_app",
           "remind", "deadline", "list_reminders", "snooze", "done", "delegate", "list_tasks", "morning_report",
           "wellbeing", "upkeep_status", "ping_test", "have_app", "list_apps", "list_folders",
           "gigs", "gig_draft", "gig_done", "briefing", "claude_updates", "health"],       # read-only: the gig desk drafts text and sends nothing
    ASK_ONCE: ["forget", "close_idle", "download", "delete", "move", "send_message", "change_setting", "install", "reply_message"],
    ASK_TWICE: ["pay", "purchase", "transfer", "trade"],
    NEVER: ["enter_password", "enter_card", "solve_captcha", "disable_audit_log"],
}

YES = re.compile(r"(yes|yeah|yep|yup|sure|confirm(ed)?|do it|go ahead|proceed|approved?|affirmative|please do|yes please|go on)", re.I)
NO = re.compile(r"(no|nope|nah|cancel|stop|don'?t|do not|never ?mind|abort|negative|forget it|leave it)", re.I)


def tier_of(action: str, overrides: dict | None = None) -> str:
    table = {k: list(v) for k, v in DEFAULT_TIERS.items()}
    for tier, names in (overrides or {}).items():
        if tier in table:
            for n in names:
                for t in table.values():
                    if n in t:
                        t.remove(n)
                table[tier].append(n)
    for tier in (NEVER, ASK_TWICE, ASK_ONCE, FREE):   # most strict wins if listed twice
        if action in table[tier]:
            return tier
    return ASK_ONCE


class Approvals:
    """One pending approval at a time. ask() returns what ODIN says; answer() reads the owner's reply."""

    def __init__(self, ttl_s: float = 60.0, clock: Callable[[], float] = time.time):
        self.ttl = ttl_s
        self.clock = clock
        self._p: dict | None = None

    def pending(self) -> bool:
        return bool(self._p and self.clock() - self._p["t"] <= self.ttl)

    def pending_tier(self) -> str | None:
        return self._p["tier"] if self.pending() else None

    def cancel(self) -> None:
        self._p = None

    def ask(self, tier: str, summary: str, run: Callable[[], Any]) -> str:
        if tier == NEVER:
            self._p = None
            return f"That I will not do for you. {summary} You must do it yourself."
        self._p = {"tier": tier, "summary": summary, "run": run, "yes": 0, "t": self.clock()}
        return f"{summary} Say yes to confirm." if tier == ASK_ONCE else f"{summary} This touches your money or your secrets. Say yes to confirm, and I will ask once more."

    def answer(self, text: str) -> tuple[str, Any] | None:
        """None = no approval was pending (or it expired). Otherwise (spoken text, result-of-run or None)."""
        p, self._p = self._p, None
        if not p or self.clock() - p["t"] > self.ttl:
            return None
        t = " ".join(text.lower().strip(" .!?,").split())
        if NO.fullmatch(t):
            return "Then it is not done.", None
        if not YES.fullmatch(t):
            return None                      # he said something else: drop the approval, treat it as a new command
        p["yes"] += 1
        need = 2 if p["tier"] == ASK_TWICE else 1
        if p["yes"] < need:
            p["t"] = self.clock()
            self._p = p
            return f"Once more, to be sure. {p['summary']} Say yes.", None
        return "", p["run"]()
