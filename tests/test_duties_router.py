"""Routing of Alfred's duties (reminders, deadlines, Claude's queue, upkeep).   python tests/test_duties_router.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from odin.brain import route_rules  # noqa: E402

fails = 0


def check(phrase, action, **args):
    global fails
    it = route_rules(phrase)
    ok = bool(it) and it.action == action and all(it.args.get(k) == v for k, v in args.items())
    print(("PASS  " if ok else "FAIL  ") + f"{phrase!r} -> {it.action if it else None} {it.args if it else ''}" + ("" if ok else f"   (want {action} {args})"))
    fails += 0 if ok else 1


def has_when(text, action, want_text, when=True):
    global fails
    it = route_rules(text)
    ok = bool(it) and it.action == action and it.args.get("text") == want_text and bool(it.args.get("when")) == when
    print(("PASS  " if ok else "FAIL  ") + f"{text!r} -> {it.action if it else None} {it.args if it else ''}" + ("" if ok else f"   (want text={want_text!r} when={when})"))
    fails += 0 if ok else 1


# reminders: persistent ones for later, plain timers for "in ten minutes"
has_when("remind me to call the site team tomorrow at 5pm", "remind", "call the site team")
has_when("remind me at 6 pm to send the invoice", "remind", "send the invoice")
has_when("remind me to submit the drawings on friday", "remind", "submit the drawings")
has_when("remind me to stretch in three hours", "remind", "stretch")
has_when("remind me to buy cable", "remind", "buy cable", when=False)
check("remind me in 10 minutes to check the oven", "timer", seconds=600)
check("remind me to check the oven in 10 minutes", "timer", seconds=600)
check("set a timer for five minutes", "timer", seconds=300)

# deadlines
has_when("deadline harbor cafe drawings friday", "deadline", "harbor cafe drawings")
has_when("add a deadline for the ASAC board on 3rd december", "deadline", "the ASAC board")
has_when("the proposal is due tomorrow at noon", "deadline", "the proposal")
check("what is due", "list_reminders")
check("what are my reminders", "list_reminders")
check("show my deadlines", "list_reminders")
check("what's due this week", "list_reminders")
check("snooze that for 20 minutes", "snooze", seconds=1200)
check("snooze", "snooze", seconds=600)
check("mark it as done", "done")
check("that's done", "done")
check("mark task 3 done", "done", id=3)

# Claude's queue
check("ask Claude to fix the cafe drawing script", "delegate", text="fix the cafe drawing script")
check("tell Claude to check my Fiverr gig descriptions", "delegate", text="check my Fiverr gig descriptions")
check("send this to Claude: the plot export fails on layer names", "delegate", text="the plot export fails on layer names")
check("what is on Claude's list", "list_tasks", who="claude")
check("what needs me", "list_tasks", who="owner")
check("morning report", "morning_report")
check("what happened overnight", "morning_report")
check("what did I miss while I was away", "morning_report")

# memory keeper
check("forget the note about cafe cleats", "forget", query="cafe cleats")
check("what do you remember about the cafe joint", "lookup", scope="local")
check("remember that the site visit is on monday", "note", text="the site visit is on monday")

# upkeep
check("close idle apps", "close_idle")
check("free up some memory", "close_idle")
check("which apps are idle", "upkeep_status")
check("test the phone ping", "ping_test")
check("snooze the water reminders for an hour", "wellbeing", mode="snooze", minutes=60)
check("pause health reminders today", "wellbeing", mode="snooze", today=True)
check("turn off health reminders", "wellbeing", mode="off")
check("turn on the health reminders", "wellbeing", mode="on")

# things that must NOT be hijacked
check("close rhino", "close_app", name="rhino")
check("open rhino", "open_app")
check("what time is it", "time")
check("take a note that the deadline moved", "note")
it = route_rules("forget it")
ok = it is None or it.action != "forget"
print(("PASS  " if ok else "FAIL  ") + "'forget it' is not a forget command")
fails += 0 if ok else 1
it = route_rules("when is the deadline for the ASAC competition")
ok = it is None or it.action not in ("deadline", "remind")
print(("PASS  " if ok else "FAIL  ") + "a QUESTION about a deadline is not a new deadline")
fails += 0 if ok else 1

print(f"\n{fails} failure(s)")
sys.exit(1 if fails else 0)
