"""Loose name matching, closing apps, and the 'which one?' flow (pure logic, runs anywhere):  python tests/test_fuzzy.py"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from odin import config, fuzzy  # noqa: E402
from odin.actions import Actions  # noqa: E402
from odin.appindex import AppIndex  # noqa: E402
from odin.brain import Intent  # noqa: E402

calls: list = []
os.startfile = lambda p, *a, **k: calls.append(str(p))  # type: ignore[attr-defined]

fails = 0


def check(name: str, cond: bool) -> None:
    global fails
    print(("PASS  " if cond else "FAIL  ") + name)
    fails += 0 if cond else 1


# ---- name scores
check("exact folder name scores 1.0", fuzzy.name_score("harbor cafe", "Harbor Cafe") >= 0.999)
check("one word of a folder name is enough", fuzzy.name_score("harbor", "Harbor Cafe Joinery") >= 0.8)
check("word order does not matter", fuzzy.name_score("cafe harbor", "harbor_cafe") >= 0.9)
check("CamelCase folder", fuzzy.name_score("mars outpost", "MarsOutpost") >= 0.9)
check("filler words are ignored", fuzzy.name_score("the harbor folder please", "Harbor Cafe") >= 0.8)
check("a small mishear still matches (rino -> Rhino)", fuzzy.name_score("rino", "Rhino") >= 0.75)
check("'photoshop' is not 'iCloud Photos'", fuzzy.name_score("photoshop", "iCloud Photos") < 0.72)
check("'photos' still finds 'iCloud Photos'", fuzzy.name_score("photos", "iCloud Photos") >= 0.8)
check("unrelated names do not match", fuzzy.name_score("harbor", "Origami Model") < 0.5)

# ---- ranking / decisions
items = [("Harbor Cafe", 1), ("Harbor Cafe Old", 2), ("Origami", 3), ("Mars Outpost", 4)]
k, v = fuzzy.decide(fuzzy.rank("origami", items))
check("one clear folder -> hit", k == "hit" and v == 3)
k, v = fuzzy.decide(fuzzy.rank("harbor cafe", items))
check("exact name beats a longer sibling", k == "hit" and v == 1)
k, v = fuzzy.decide(fuzzy.rank("renders", [("Renders", "a"), ("Renders", "b"), ("Other", "c")]))
check("the same exact name in two places -> asks", k == "ask" and len(v) == 2)
k, v = fuzzy.decide(fuzzy.rank("harbor", items))
check("two equally good folders -> asks which", k == "ask" and len(v) == 2)
k, v = fuzzy.decide(fuzzy.rank("banana split", items))
check("nothing close -> none", k == "none")

# ---- which windows belong to the app
W = lambda hwnd, pid, title, exe, cls="X": {"hwnd": hwnd, "pid": pid, "title": title, "exe": exe, "cls": cls}  # noqa: E731
wins = [
    W(1, 100, "Untitled - Rhino 8", r"C:\Program Files\Rhino 8\System\Rhino.exe"),
    W(2, 100, "Perspective", r"C:\Program Files\Rhino 8\System\Rhino.exe"),
    W(3, 200, "Rhino - File Explorer", r"C:\Windows\explorer.exe", "CabinetWClass"),
    W(4, 300, "Dia", r"C:\Users\w\AppData\Local\Dia\Dia.exe"),
    W(5, 400, "Calculator", r"C:\Windows\System32\ApplicationFrameHost.exe"),
    W(6, 500, "", r"C:\x\hidden.exe"),
    W(7, 600, "ODIN", r"C:\py\pythonw.exe"),
    W(8, 700, "", r"C:\Windows\explorer.exe", "Shell_TrayWnd"),
    W(9, 800, "Document1 - Word", r"C:\Program Files\Microsoft Office\root\Office16\WINWORD.EXE"),
]
got = {w["hwnd"] for w in fuzzy.match_windows(["rhino"], wins, ["Rhino"])}
check("close rhino -> Rhino.exe windows only (not the Explorer folder named Rhino)", got == {1, 2})
got = {w["hwnd"] for w in fuzzy.match_windows(["Rhino 8"], wins, [])}
check("close 'Rhino 8' without a known target still finds Rhino.exe", got == {1, 2})
got = {w["hwnd"] for w in fuzzy.match_windows(["calculator"], wins, ["calc"])}
check("Calculator (hosted by ApplicationFrameHost) found by its title", got == {5})
got = {w["hwnd"] for w in fuzzy.match_windows(["word"], wins, [])}
check("close word -> WINWORD.EXE", got == {9})
check("never matches ODIN itself, even by name", not fuzzy.match_windows(["python"], wins, [], own_pids={600}))
check("never matches the taskbar", not fuzzy.match_windows(["explorer"], [wins[7]], []))
check("an app that is not running matches nothing", not fuzzy.match_windows(["photoshop"], wins, ["Photoshop"]))

# ---- actions: folder fuzziness and the which-one flow
with tempfile.TemporaryDirectory() as d:
    tmp = Path(d)
    for sub in ("Harbor Cafe Joinery", "Harbor Terminal Study", "Origami Model", "Mars_Outpost/renders"):
        (tmp / "ok" / sub).mkdir(parents=True)
    (tmp / "data").mkdir()
    cfg = config.load()
    cfg["paths"]["allowed_folders"] = [(tmp / "ok").resolve()]
    cfg["paths"]["allow_all_drives"] = False
    cfg["paths"]["deny_folders"] = []    # the temp folder lives under AppData on Windows
    cfg["paths"]["data_dir"] = tmp / "data"
    cfg["folder_aliases"] = {}
    a = Actions(cfg, AppIndex(tmp / "data"))
    a.apps.entries = [{"name": "Rhino 8", "lnk": str(tmp / "Rhino 8.lnk"), "target": ""},
                      {"name": "Notes", "lnk": str(tmp / "Notes.lnk"), "target": ""}]

    calls.clear()
    r = a.execute(Intent("open_folder", {"name": "origami"}))
    check("'origami' opens 'Origami Model'", r.ok and calls and calls[0].endswith("Origami Model"))
    calls.clear()
    r = a.execute(Intent("open_folder", {"name": "mars outpost"}))
    check("'mars outpost' opens 'Mars_Outpost'", r.ok and calls and calls[0].endswith("Mars_Outpost"))

    calls.clear()
    r = a.execute(Intent("open_folder", {"name": "harbor"}))
    check("'harbor' is ambiguous -> he asks which, opens nothing", r.ok and not calls and a.pending and "Harbor Cafe Joinery" in r.text)
    r = a.try_pending("the second one")
    check("'the second one' opens the second option", r is not None and r.ok and len(calls) == 1 and calls[0].endswith("Harbor Terminal Study"))
    calls.clear()
    a.execute(Intent("open_folder", {"name": "harbor"}))
    r = a.try_pending("first")
    check("'first' opens the first option", r is not None and r.ok and len(calls) == 1 and calls[0].endswith("Harbor Cafe Joinery"))
    calls.clear()
    a.execute(Intent("open_folder", {"name": "harbor"}))
    r = a.try_pending("terminal")
    check("answering by a word of the name works", r is not None and calls and calls[0].endswith("Harbor Terminal Study"))
    calls.clear()
    a.execute(Intent("open_folder", {"name": "harbor"}))
    r = a.try_pending("never mind")
    check("'never mind' drops the question", r is not None and not calls and a.pending is None)
    a.execute(Intent("open_folder", {"name": "harbor"}))
    r = a.try_pending("what time is it")
    check("an unrelated sentence is not taken as the answer", r is None and a.pending is None)

    calls.clear()
    r = a.execute(Intent("open_app", {"name": "origami"}))
    check("open_app falls back to a folder of that name", r.ok and calls and calls[0].endswith("Origami Model"))
    calls.clear()
    r = a.execute(Intent("open_app", {"name": "rhino"}))
    check("open_app still opens the program for a program name", r.ok and calls == [str(tmp / "Rhino 8.lnk")])
    check("it remembers the last app for 'close it'", a.last_app and a.last_app["name"] == "Rhino 8")

    calls.clear()
    r = a.execute(Intent("open_app", {"name": "rhino and notes"}))
    check("'rhino and notes' opens both programs", r.ok and sorted(calls) == sorted([str(tmp / "Rhino 8.lnk"), str(tmp / "Notes.lnk")]) and "Rhino 8" in r.text and "Notes" in r.text)
    calls.clear()
    r = a.execute(Intent("open_app", {"name": "rhino and blorp"}))
    check("one known, one unknown: opens the known and names the unknown", r.ok and len(calls) == 1 and "blorp" in r.text)
    check("open_app with no name asks which", not a.execute(Intent("open_app", {})).ok)

    # close_app end to end with a fake window list
    from odin import winctl
    closed: list = []
    winctl.list_windows = lambda: wins  # type: ignore[assignment]
    winctl.own_pids = lambda: {600}  # type: ignore[assignment]
    winctl.close_windows = lambda h: (closed.extend(h), len(h))[1]  # type: ignore[assignment]
    r = a.execute(Intent("close_app", {"name": ""}))
    check("'close it' closes the app opened last (Rhino) and only that", r.ok and sorted(closed) == [1, 2] and "Rhino" in r.text)
    closed.clear()
    r = a.execute(Intent("close_app", {"name": "photoshop"}))
    check("closing an app that is not running says so and closes nothing", not r.ok and not closed)
    r = a.execute(Intent("close_app", {"name": "rhino"}))
    check("'close rhino' by name", r.ok and sorted(closed) == [1, 2])
    closed.clear()
    r = a.execute(Intent("close_app", {"name": "rhino and photoshop"}))
    check("close two names: closes the running one, reports the other", r.ok and sorted(closed) == [1, 2] and "photoshop" in r.text)
    a.last_app = None
    r = a.execute(Intent("close_app", {"name": ""}))
    check("'close it' with nothing opened asks what to close", not r.ok)

print(f"\n{fails} failure(s)")


def test_fuzzy():
    assert fails == 0


if __name__ == "__main__":
    sys.exit(1 if fails else 0)
