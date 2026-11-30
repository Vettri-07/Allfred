"""Alfred's duties through the action layer (all data in a temp folder).   python tests/test_duties_actions.py"""
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from odin import config, winctl  # noqa: E402
from odin.actions import Actions, Result  # noqa: E402
from odin.appindex import AppIndex  # noqa: E402
from odin.brain import Intent  # noqa: E402
from odin.upkeep import IdleTracker, Wellbeing  # noqa: E402

fails = 0


def check(name, cond):
    global fails
    print(("PASS  " if cond else "FAIL  ") + name)
    fails += 0 if cond else 1


def make(tmp: Path) -> Actions:
    (tmp / "data").mkdir()
    cfg = config.load()
    cfg["ping"] = {**cfg["ping"], "enabled": False, "topic": ""}       # tests must never ping his real phone
    cfg["remote"] = {**cfg["remote"], "enabled": False, "owner_id": ""}
    cfg["upkeep"] = {**cfg["upkeep"], "idle_closer": "log"}   # the live config may be in close mode; these tests are about log mode
    cfg["root"] = tmp
    cfg["paths"]["data_dir"] = tmp / "data"
    cfg["paths"]["allowed_folders"] = [tmp]
    cfg["paths"]["allow_all_drives"] = False
    cfg["paths"]["deny_folders"] = []
    cfg["folder_aliases"] = {}
    a = Actions(cfg, AppIndex(tmp / "data"))
    a.notes = tmp / "data" / "notes.md"
    return a


def say_yes(a, word="yes"):
    r = a.try_approval(word)
    return r


with tempfile.TemporaryDirectory() as d:
    tmp = Path(d)
    a = make(tmp)
    fut = (datetime.now() + timedelta(days=1)).replace(microsecond=0)

    r = a.execute(Intent("remind", {"text": "call the site team", "when": fut.isoformat()}))
    check("remind stores a persistent reminder", r.ok and len(a.reminders.open_items()) == 1 and "site team" in r.text)
    check("remind without a time asks when", not a.execute(Intent("remind", {"text": "x", "when": ""})).ok)
    check("remind without text asks what", not a.execute(Intent("remind", {"text": "", "when": fut.isoformat()})).ok)
    past = (datetime.now() - timedelta(hours=1)).isoformat()
    check("a time already past is refused", not a.execute(Intent("remind", {"text": "x", "when": past})).ok)
    r = a.execute(Intent("deadline", {"text": "Harbor cafe drawings", "when": (fut + timedelta(days=3)).isoformat()}))
    check("deadline stored", r.ok and [x["kind"] for x in a.reminders.open_items()] == ["reminder", "deadline"])
    r = a.execute(Intent("list_reminders"))
    check("list reads them back in due order", r.ok and r.text.index("site team") < r.text.index("Harbor"))
    check("snooze works on the last one", a.execute(Intent("snooze", {"seconds": 1200})).ok)
    check("done strikes the last", a.execute(Intent("done", {})).ok and len(a.reminders.open_items()) == 1)

    r = a.execute(Intent("delegate", {"text": "fix the cafe drawing script"}))
    check("delegate writes the queue file for Claude", r.ok and "fix the cafe drawing script" in (tmp / "tasks-for-claude.md").read_text(encoding="utf-8"))
    check("delegate with no text asks", not a.execute(Intent("delegate", {"text": ""})).ok)
    check("claude list reads back", "fix the cafe drawing script" in a.execute(Intent("list_tasks", {"who": "claude"})).text)
    w = a.tasks.escalate("login needs a code")
    check("owner list reads back and acknowledges", "login needs a code" in a.execute(Intent("list_tasks", {"who": "owner"})).text and a.tasks.needs_owner()[0]["acked"])
    a.last_kind = "task"
    check("'that is done' resolves the NEEDS OWNER item when it was the last thing said", a.execute(Intent("done", {})).ok and a.tasks.needs_owner() == [])
    check("done with a task number", a.execute(Intent("done", {"id": 1})).ok and a.tasks.for_claude() == [])

    # ---- forget: asks first, keeps a copy
    a.notes.write_text("- 2026-11-20 10:00  cafe cleats are 18 mm ply\n- 2026-11-21 11:00  call the site team\n- 2026-11-22 09:00  cafe joint drawing AC-FX-01\n", encoding="utf-8")
    r = a.execute(Intent("forget", {"query": "the note about cafe"}))
    check("forget asks before touching anything", "2 lines" in r.text and "yes" in r.text.lower() and len(a.notes.read_text(encoding="utf-8").splitlines()) == 3)
    r = say_yes(a, "no")
    check("no leaves the notes alone", len(a.notes.read_text(encoding="utf-8").splitlines()) == 3 and not list(tmp.glob("data/notes.bak-*")))
    a.execute(Intent("forget", {"query": "cafe"}))
    check("other speech drops the question and is a new command", a.try_approval("open rhino") is None and len(a.notes.read_text(encoding="utf-8").splitlines()) == 3)
    a.execute(Intent("forget", {"query": "cafe"}))
    r = say_yes(a)
    left = a.notes.read_text(encoding="utf-8")
    check("yes strikes only the matching lines", r is not None and "site team" in left and "cafe" not in left)
    check("a dated copy of the notes is kept", len(list((tmp / "data").glob("notes.bak-*.md"))) == 1)
    check("forget with nothing matching says so", not a.execute(Intent("forget", {"query": "zebra"})).ok)
    check("forget with no words asks what", not a.execute(Intent("forget", {"query": "the note"})).ok)

    # ---- idle apps
    check("close_idle with no tracker data is calm", a.execute(Intent("close_idle")).text != "")
    it = IdleTracker(idle_hours=0.01, tick_s=60)
    for i in range(90):
        it.observe([{"hwnd": 1, "pid": 9, "exe": r"C:\Tools\Blender\blender.exe", "title": "scene", "cls": "x"},
                    {"hwnd": 2, "pid": 8, "exe": r"C:\Tools\Other\other.exe", "title": "x", "cls": "x"}], 2, 1000.0 + i * 60)
    a.idle_tracker = it
    st = a.execute(Intent("upkeep_status")).text
    check("upkeep status names the idle app and says nothing is closed in log mode", "blender" in st.lower() and "nothing is closed" in st)
    closed = []
    real = winctl.close_windows
    winctl.close_windows = lambda h: closed.append(list(h)) or len(h)
    r = a.execute(Intent("close_idle"))
    check("close_idle asks first and names the app", "blender" in r.text.lower() and closed == [])
    say_yes(a)
    check("yes closes it politely", closed == [[1]])
    a.execute(Intent("close_idle"))
    say_yes(a, "cancel")
    check("cancel closes nothing more", closed == [[1]])
    winctl.close_windows = real

    # ---- wellbeing
    a.wellbeing = Wellbeing()
    check("wellbeing off", a.execute(Intent("wellbeing", {"mode": "off"})).ok and a.wellbeing.enabled is False)
    check("wellbeing on", a.execute(Intent("wellbeing", {"mode": "on"})).ok and a.wellbeing.enabled is True)
    check("wellbeing snooze", a.execute(Intent("wellbeing", {"mode": "snooze", "minutes": 60})).ok and a.wellbeing.snooze_until > 0)

    # ---- ping off by default; morning report
    check("ping test refuses politely when not set up", not a.execute(Intent("ping_test")).ok)
    a.alert_log.append((datetime.now().timestamp(), "Drive E has only 6 percent free"))
    a.tasks.escalate("Night watch: login test needs a code")
    r = a.execute(Intent("morning_report"))
    rep = next((tmp / "data" / "reports").glob("morning-*.md")).read_text(encoding="utf-8")
    check("morning report is written and spoken", r.ok and "Drive E" in rep and "Night watch" in rep and r.text)

    # ---- approval tiers in execute(): money needs two yeses; an unlisted action is never silently free
    paid = []
    a.do_pay = lambda it: paid.append(1) or Result("Paid.")
    r = a.execute(Intent("pay", {}))
    check("a payment is held for approval", paid == [] and "yes" in r.text.lower())
    say_yes(a)
    check("one yes is not enough for money", paid == [] and a.approvals.pending())
    say_yes(a)
    check("the second yes pays", paid == [1])
    a.do_frobnicate = lambda it: paid.append(2) or Result("Done.")
    a.execute(Intent("frobnicate", {}))
    check("an action nobody classified asks first", paid == [1])
    a.approvals.answer("no")
    check("free actions are untouched", a.execute(Intent("time")).ok)

print(f"\n{fails} failure(s)")
sys.exit(1 if fails else 0)
