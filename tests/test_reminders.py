"""Reminders, deadline guard, and approval tiers.   python tests/test_reminders.py"""
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from odin.reminders import Reminders, find_when  # noqa: E402
from odin.tiers import ASK_ONCE, ASK_TWICE, FREE, NEVER, Approvals, tier_of  # noqa: E402

fails = 0


def check(name, cond):
    global fails
    print(("PASS  " if cond else "FAIL  ") + name)
    fails += 0 if cond else 1


NOW = datetime(2026, 11, 28, 20, 0)          # a Saturday, 8 PM


def w(text):
    d, rest = find_when(text, NOW)
    return (d.strftime("%Y-%m-%d %H:%M") if d else None), rest


check("in 2 hours", w("call Sam in 2 hours")[0] == "2026-11-28 22:00")
check("in half an hour", w("stretch in half an hour")[0] == "2026-11-28 20:30")
check("in three days", w("renew licence in three days")[0] == "2026-12-01 20:00")
check("tomorrow at 5pm", w("send the invoice tomorrow at 5pm") == ("2026-11-29 17:00", "send the invoice"))
check("tomorrow, no time = 9 AM", w("tomorrow submit the drawings")[0] == "2026-11-29 09:00")
check("friday = next friday", w("the deadline is friday")[0] == "2026-12-04 09:00")
check("saturday said on a saturday = today", w("on saturday")[0] == "2026-11-28 09:00")
check("next saturday = a week on", w("next saturday at 10 am")[0] == "2026-12-05 10:00")
check("at 9:30 pm today", w("at 9:30 pm")[0] == "2026-11-28 21:30")
check("bare clock already passed -> tomorrow", w("at 7 am call mum")[0] == "2026-11-29 07:00")
check("24 hour clock", w("meeting at 17:45 tomorrow")[0] == "2026-11-29 17:45")
check("on 3rd december", w("report due on 3rd december")[0] == "2026-12-03 09:00")
check("december 3 and a past date rolls to next year", w("on 2 november")[0] == "2027-11-02 09:00")
check("no time phrase", w("buy milk") == (None, "buy milk"))
check("a plain number is not a time", w("write 5 notes")[0] is None)

with tempfile.TemporaryDirectory() as d:
    clock = {"now": NOW}
    r = Reminders(Path(d) / "r.json", clock=lambda: clock["now"])

    a = r.add("call the site team", NOW + timedelta(minutes=10))
    check("reminder is open", len(r.open_items()) == 1)
    check("not due yet -> silent", r.tick() == [])
    clock["now"] = NOW + timedelta(minutes=11)
    ev = r.tick()
    check("reminder fires once when due", len(ev) == 1 and ev[0][1] == "due" and ev[0][0]["id"] == a["id"])
    check("reminder does not fire twice", r.tick() == [])
    check("last_id is the one announced", r.last_id == a["id"])

    r2 = Reminders(Path(d) / "r.json", clock=lambda: clock["now"])
    check("survives a restart", len(r2.open_items()) == 1)
    r2.snooze(600, a["id"])
    check("snooze re-arms it", r2.tick() == [])
    clock["now"] += timedelta(minutes=11)
    check("snoozed reminder fires again", len(r2.tick()) == 1)
    r2.done(a["id"])
    check("done removes it", r2.open_items() == [])

    clock["now"] = NOW
    dl = r2.add("Harbor cafe drawings", NOW + timedelta(days=5), kind="deadline")
    check("deadline far off is silent", r2.tick() == [])
    clock["now"] = NOW + timedelta(days=2, hours=1)          # 2.96 days left: the 72 h mark
    ev = r2.tick()
    check("72 h warning", len(ev) == 1 and ev[0][1] == "warn")
    check("warning text names the task", "Harbor cafe drawings" in r2.announce_text(ev[0][0], "warn", "boss"))
    check("no repeat of the same mark", r2.tick() == [])
    clock["now"] = NOW + timedelta(days=4, hours=22)          # 2 h left: skips 24 h, lands on 3 h only
    ev = r2.tick()
    check("late discovery gives ONE warning, not a pile", len(ev) == 1 and ev[0][1] == "warn")
    clock["now"] = NOW + timedelta(days=5, minutes=5)
    check("due moment", [k for _, k in r2.tick()] == ["due"])
    clock["now"] = NOW + timedelta(days=5, hours=2, minutes=5)
    check("late nag", [k for _, k in r2.tick()] == ["late"])
    r2.snooze(8 * 3600)
    clock["now"] = NOW + timedelta(days=5, hours=6, minutes=30)      # the 6 h-late nag is due, but he snoozed
    check("snoozed deadline stays quiet", r2.tick() == [])
    clock["now"] = NOW + timedelta(days=5, hours=11)
    check("then nags again", len(r2.tick()) == 1)
    r2.done(dl["id"])
    check("deadline done", r2.open_items() == [])

    (Path(d) / "r.json").write_text("{not json", encoding="utf-8")
    r3 = Reminders(Path(d) / "r.json", clock=lambda: clock["now"])
    check("corrupt file does not crash", r3.open_items() == [] and (Path(d) / "r.json.corrupt").exists())

# ---- tiers
check("open_app is free", tier_of("open_app") == FREE)
check("forget needs one yes", tier_of("forget") == ASK_ONCE)
check("pay needs two", tier_of("pay") == ASK_TWICE)
check("password entry never", tier_of("enter_password") == NEVER)
check("unknown action is ask_once, never free", tier_of("brand_new_thing") == ASK_ONCE)
check("config can tighten", tier_of("note", {"ask_once": ["note"]}) == ASK_ONCE)

t = {"now": 0.0}
ap = Approvals(ttl_s=60, clock=lambda: t["now"])
ran = []
msg = ap.ask(ASK_ONCE, "Forget the cafe note.", lambda: ran.append(1) or "done")
check("ask_once prompts", "yes" in msg.lower() and ap.pending())
check("yes runs it once", ap.answer("yes") == ("", "done") and ran == [1] and not ap.pending())
ap.ask(ASK_ONCE, "Forget it.", lambda: ran.append(2))
check("no cancels", ap.answer("no")[1] is None and ran == [1])
ap.ask(ASK_ONCE, "x", lambda: ran.append(3))
check("other speech drops the approval and is a new command", ap.answer("open rhino") is None and ran == [1])
ap.ask(ASK_ONCE, "x", lambda: ran.append(4))
t["now"] = 120.0
check("expired approval is ignored", ap.answer("yes") is None and ran == [1])
ap.ask(ASK_TWICE, "Pay 500 rupees.", lambda: ran.append(5))
first = ap.answer("yes")
check("first yes on a payment does NOT run it", first is not None and first[1] is None and ran == [1] and ap.pending())
second = ap.answer("yes")
check("second yes runs it", second is not None and ran == [1, 5])
ap.ask(ASK_TWICE, "Pay.", lambda: ran.append(6))
ap.answer("yes")
ap.answer("no")
check("a no between the two yeses cancels", ran == [1, 5])
check("never refuses outright", "yourself" in ap.ask(NEVER, "Enter the password.", lambda: ran.append(7)) and not ap.pending() and ran == [1, 5])

print(f"\n{fails} failure(s)")
sys.exit(1 if fails else 0)
