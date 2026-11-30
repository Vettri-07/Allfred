"""Night watch: pass / fail / human-needed, no duplicates, auto-tick when fixed.   python tests/test_night_watch.py"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from night_watch import load_watches, run_watch  # noqa: E402
from odin.tasks import Tasks  # noqa: E402

fails = 0


def check(name, cond):
    global fails
    print(("PASS  " if cond else "FAIL  ") + name)
    fails += 0 if cond else 1


def w(name, code, timeout=30):
    return {"name": name, "cwd": None, "command": [sys.executable, "-c", code], "timeout_s": timeout}


with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    ts = Tasks(d, d / "t.md")

    check("a passing check queues nothing", run_watch(w("A", "print('ok')"), ts) == "pass" and ts.items() == [])
    check("a failing check queues ONE task for Claude", run_watch(w("B", "import sys; print('AssertionError: cleat width'); sys.exit(1)"), ts) == "fail"
          and len(ts.for_claude()) == 1 and "cleat width" in ts.for_claude()[0]["detail"])
    run_watch(w("B", "import sys; print('AssertionError: cleat width'); sys.exit(1)"), ts)
    check("the same failure the next night is not queued twice", len(ts.for_claude()) == 1)
    check("fixed -> the task is ticked off by itself", run_watch(w("B", "print('fine')"), ts) == "pass" and ts.for_claude() == []
          and [t["note"] for t in ts.items() if t["status"] == "done"] == ["now passing"])
    check("a login/code failure goes to NEEDS OWNER, not to Claude", run_watch(w("C", "import sys; print('Please enter the verification code'); sys.exit(2)"), ts) == "human"
          and len(ts.needs_owner()) == 1 and ts.for_claude() == [])
    run_watch(w("C", "import sys; print('Please enter the verification code'); sys.exit(2)"), ts)
    check("and is not escalated twice", len(ts.needs_owner()) == 1)
    check("a hang is reported as a timeout, not a crash", run_watch(w("D", "import time; time.sleep(20)", timeout=1), ts) == "timeout")
    check("a missing program is a failure, not a crash", run_watch({"name": "E", "cwd": None, "command": ["definitely-not-a-program-xyz"], "timeout_s": 5}, ts) == "fail")

    p = d / "night-watch.toml"
    check("no config file means nothing watched", load_watches(p) == [])
    p.write_text('[[watch]]\nname = "ok"\ncommand = ["python", "x.py"]\n[[watch]]\nname = "bad"\ncommand = "python x.py"\n[[watch]]\ncommand = ["a"]\n', encoding="utf-8")
    ws = load_watches(p)
    check("only list-form commands with a name are accepted (never a shell string)", [x["name"] for x in ws] == ["ok"])

print(f"\n{fails} failure(s)")
sys.exit(1 if fails else 0)
