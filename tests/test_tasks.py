"""Task queue, NEEDS OWNER escalation, morning report, phone ping.   python tests/test_tasks.py"""
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from odin.ping import Pinger, make_topic  # noqa: E402
from odin.tasks import Tasks, morning_report, spoken_summary  # noqa: E402

fails = 0


def check(name, cond):
    global fails
    print(("PASS  " if cond else "FAIL  ") + name)
    fails += 0 if cond else 1


T0 = datetime(2026, 11, 28, 22, 0)
clock = {"now": T0}

with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    ts = Tasks(d, d / "tasks-for-claude.md", clock=lambda: clock["now"])

    a = ts.add("Fix the cafe drawing script", "AC-FX-01 fails on layer names")
    check("task added for Claude", len(ts.for_claude()) == 1 and ts.for_claude()[0]["id"] == a["id"])
    md = (d / "tasks-for-claude.md").read_text(encoding="utf-8")
    check("markdown lists it", "Fix the cafe drawing script" in md and "#1" in md and "- [ ]" in md)

    (d / "inbox").mkdir()
    (d / "inbox" / "done-1.md").write_text("# Fixed: layer names were upper case\nmore text that must be ignored\n", encoding="utf-8")
    (d / "inbox" / "done-abc.md").write_text("junk", encoding="utf-8")
    got = ts.sync_inbox(d / "inbox")
    check("inbox ticks the task off with the first line only", len(got) == 1 and got[0]["note"] == "Fixed: layer names were upper case")
    check("inbox file moved aside, junk name ignored", (d / "inbox" / "processed" / "done-1.md").exists() and (d / "inbox" / "done-abc.md").exists())
    check("done task leaves the open list", ts.for_claude() == [])
    check("markdown shows it ticked", "- [x] #1" in (d / "tasks-for-claude.md").read_text(encoding="utf-8"))
    check("nonexistent inbox is fine", ts.sync_inbox(d / "nope") == [])

    w = ts.escalate("Test needs a human check", "login page asks for a code")
    check("escalation is NEEDS OWNER", ts.needs_owner()[0]["id"] == w["id"])
    clock["now"] = T0 + timedelta(minutes=5)
    check("quiet before 10 minutes", ts.tick() == [])
    clock["now"] = T0 + timedelta(minutes=11)
    ev = ts.tick()
    check("ping at 10 minutes", [k for _, k in ev] == ["ping"])
    check("ping fires once", ts.tick() == [])
    clock["now"] = T0 + timedelta(minutes=31)
    check("unresolved at 30 minutes", [k for _, k in ts.tick()] == ["unresolved"] and len(ts.unresolved()) == 1)
    check("unresolved shows in the markdown", "## UNRESOLVED" in (d / "tasks-for-claude.md").read_text(encoding="utf-8")
          and "Test needs a human check" in (d / "tasks-for-claude.md").read_text(encoding="utf-8").split("## UNRESOLVED")[1].split("## Done")[0])

    rep = morning_report(ts, ["Harbor cafe drawings, Friday at 9 AM"], ["Disk E: under 10 percent free"], ["Rhino idle 5.4 h"], since=T0 - timedelta(hours=1))
    check("report puts UNRESOLVED first", rep.index("UNRESOLVED") < rep.index("Deadlines"))
    check("report has all sections", all(s in rep for s in ("Waiting on you", "Done while you were away", "With Claude", "Machine alerts", "Idle apps")))
    check("report names the fixed task", "Fixed: layer names" in rep)
    sp = spoken_summary(ts, 1, 1, "boss")
    check("spoken summary is short and counts", "1 unresolved matter need" in sp and len(sp) < 220)

    ts.ack(w["id"])
    check("ack clears unresolved", ts.unresolved() == [])
    w2 = ts.escalate("Second item")
    clock["now"] += timedelta(minutes=12)
    ts.tick()
    check("ack_all stops pings for the rest", ts.ack_all_owner() == 1)
    clock["now"] += timedelta(hours=2)
    check("acknowledged item is never unresolved", ts.tick() == [])
    ts.resolve(w2["id"], "handled")
    check("resolve works on the last id", ts.needs_owner() == [] or all(r["id"] != w2["id"] for r in ts.needs_owner()))
    ts2 = Tasks(d, d / "tasks-for-claude.md", clock=lambda: clock["now"])
    check("tasks survive a restart", len(ts2.items()) == 3)
    check("empty report is calm", "quiet" in spoken_summary(Tasks(d / "x", d / "x" / "t.md"), 0, 0, "boss"))


# ---- phone ping
class FakeResp:
    status = 200
    def __enter__(self): return self
    def __exit__(self, *a): return False


calls = []
def opener(req, timeout=0):
    calls.append((req.full_url, req.data, dict(req.header_items())))
    return FakeResp()


day = datetime(2026, 11, 28, 14, 0)
topic = make_topic()
check("generated topic is long and valid", len(topic) >= 16)
cfg_on = {"ping": {"enabled": True, "topic": topic}}
check("off by default", not Pinger({}).enabled and Pinger({}).send("x")[0] is False)
check("enabled needs a long topic", not Pinger({"ping": {"enabled": True, "topic": "short"}}).enabled)
check("http server refused", not Pinger({"ping": {"enabled": True, "topic": topic, "server": "http://x.test"}}).enabled)
p = Pinger(cfg_on, opener=opener, clock=lambda: day)
ok, why = p.send("ODIN needs you", "Test needs a human check\nwith a newline")
check("sends to ntfy over https", ok and calls[0][0] == f"https://ntfy.sh/{topic}")
check("message is one line", b"\n" not in calls[0][1])
check("priority normal", calls[0][2].get("Priority") == "3")
pq = Pinger(cfg_on, opener=opener, clock=lambda: datetime(2026, 11, 28, 2, 0))
calls.clear()
check("quiet hours hold it back", pq.send("x") == (False, "quiet hours") and not calls)
check("urgent breaks quiet hours", pq.send("x", urgent=True)[0] and calls[0][2].get("Priority") == "5")
pl = Pinger({"ping": {"enabled": True, "topic": topic, "max_per_hour": 2}}, opener=opener, clock=lambda: day)
pl.send("a"); pl.send("b")
check("hourly limit", pl.send("c") == (False, "hourly limit"))
def boom(req, timeout=0): raise OSError("offline")
check("network failure never raises", Pinger(cfg_on, opener=boom, clock=lambda: day).send("x")[0] is False)

print(f"\n{fails} failure(s)")
sys.exit(1 if fails else 0)
