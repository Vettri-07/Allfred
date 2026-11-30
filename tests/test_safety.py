"""Safety tests for the action layer. launch calls are mocked, so nothing opens on screen.
    python tests/test_safety.py"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from odin import config  # noqa: E402
from odin.actions import Actions  # noqa: E402
from odin.appindex import AppIndex  # noqa: E402
from odin.brain import Intent  # noqa: E402

calls: list = []
os.startfile = lambda p, *a, **k: calls.append(("startfile", str(p)))  # type: ignore[attr-defined]
subprocess.Popen = lambda cmd, *a, **k: calls.append(("popen", list(cmd) if isinstance(cmd, (list, tuple)) else cmd))  # type: ignore[assignment]

fails = 0


def check(name: str, cond: bool) -> None:
    global fails
    print(("PASS  " if cond else "FAIL  ") + name)
    fails += 0 if cond else 1


def make(tmp: Path) -> Actions:
    (tmp / "ok" / "sub").mkdir(parents=True)
    (tmp / "outside").mkdir()
    (tmp / "data").mkdir()
    cfg = config.load()
    cfg["paths"]["allowed_folders"] = [(tmp / "ok").resolve()]
    cfg["paths"]["allow_all_drives"] = False
    cfg["paths"]["deny_folders"] = []    # the temp folder lives under AppData on Windows
    cfg["paths"]["data_dir"] = tmp / "data"
    cfg["folder_aliases"] = {"ok": (tmp / "ok").resolve()}
    a = Actions(cfg, AppIndex(tmp / "data"))
    a.notes = tmp / "data" / "notes.md"
    a.apps.entries = [{"name": "Rhino 8", "lnk": str(tmp / "Rhino 8.lnk"), "target": ""}]
    return a


with tempfile.TemporaryDirectory() as d:
    tmp = Path(d)
    a = make(tmp)
    (tmp / "ok" / "plan_final.txt").write_text("x")
    (tmp / "ok" / "run_me.exe").write_text("x")
    (tmp / "outside" / "secret_plan.txt").write_text("x")

    calls.clear()
    r = a.execute(Intent("open_folder", {"name": str(tmp / "outside")}))
    check("open_folder outside allowed list is refused", not r.ok and not calls)
    r = a.execute(Intent("open_folder", {"name": "C:\\Windows\\System32"}))
    check("open_folder System32 is refused", not r.ok and not calls)
    r = a.execute(Intent("open_folder", {"name": "ok"}))
    check("open_folder alias inside allowed list works", r.ok and calls and calls[0][0] == "startfile")

    calls.clear()
    r = a.execute(Intent("find_files", {"query": "secret plan"}))
    check("find_files does not look outside allowed folders", not r.ok)
    r = a.execute(Intent("find_files", {"query": "plan final"}))
    check("find_files finds files inside allowed folders", r.ok and a.last_results and a.last_results[0].name == "plan_final.txt")

    calls.clear()
    a.execute(Intent("open_last"))
    check("open_last opens an ordinary file", calls == [("startfile", str(a.last_results[0]))])

    calls.clear()
    a.execute(Intent("find_files", {"query": "run me"}))
    r = a.execute(Intent("open_last"))
    check("open_last NEVER runs an .exe (shows it in Explorer instead)",
          not any(c[0] == "startfile" for c in calls) and any(c[0] == "popen" and "/select," in c[1] for c in calls))

    calls.clear()
    r = a.execute(Intent("open_app", {"name": "format c drive"}))
    check("open_app with an unknown name launches nothing", not r.ok and not calls)
    r = a.execute(Intent("open_app", {"name": "rhino"}))
    check("open_app launches only the indexed shortcut", r.ok and calls == [("startfile", str(tmp / "Rhino 8.lnk"))])

    check("timer of 0 s is refused", not a.execute(Intent("timer", {"seconds": 0})).ok)
    check("timer over 24 h is refused", not a.execute(Intent("timer", {"seconds": 999999})).ok)
    check("timer of 5 min is accepted", a.execute(Intent("timer", {"seconds": 300})).ok)

    check("unknown action is refused", not a.execute(Intent("delete_everything", {"path": "C:\\"})).ok)
    check("there is no delete / run / shell action",
          not any(hasattr(a, "do_" + n) for n in ("delete", "remove", "run", "shell", "exec", "install", "pay", "send", "move", "rename")))

    a.execute(Intent("note", {"text": "line one\nINJECTED - second line"}))
    lines = [ln for ln in a.notes.read_text().splitlines() if ln.strip()]
    check("a note cannot inject extra lines", len(lines) == 1)

print(f"\n{fails} failure(s)")
sys.exit(1 if fails else 0)
