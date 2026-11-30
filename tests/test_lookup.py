"""Lookup / study / learn-folder flows with a fake brain and a fake web.   python tests/test_lookup.py"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from odin import config, web  # noqa: E402
from odin.actions import Actions  # noqa: E402
from odin.appindex import AppIndex  # noqa: E402
from odin.brain import Intent  # noqa: E402
from odin.knowledge import Knowledge  # noqa: E402

fails = 0


def check(name, cond):
    global fails
    print(("PASS  " if cond else "FAIL  ") + name)
    fails += 0 if cond else 1


def settle(k):
    import time
    time.sleep(0.3)
    while k._busy:
        time.sleep(0.1)
    k.refresh()


class FakeBrain:
    def __init__(self):
        self.asked = []

    def answer_from(self, q, ctx):
        self.asked.append((q, ctx))
        return "Rhino is a NURBS modelling program." if "rhino" in ctx.lower() else ""

    def notes_from(self, topic, ctx):
        return "- fact one\n- fact two\n- fact three"


fetched = []


def fake_gather(q, timeout=7, n=4, deep=False):
    fetched.append(q)
    if "nothing" in q:
        return []
    return [web.Source("Rhino", "https://example.org/rhino", "Rhinoceros is a 3D modelling program based on NURBS.", "wikipedia")]


web.gather = fake_gather

with tempfile.TemporaryDirectory() as d:
    tmp = Path(d).resolve()
    (tmp / "data").mkdir()
    (tmp / "lib").mkdir()
    (tmp / "lib" / "cafe.md").write_text("Harbor cafe joint: mirrored plywood cleats fixed to MDF, drawing AC-FX-01.\n" * 3)
    cfg = config.load()
    cfg["paths"]["data_dir"] = tmp / "data"
    cfg["paths"]["deny_folders"] = []
    cfg["paths"]["allow_all_drives"] = False
    cfg["paths"]["allowed_folders"] = [tmp]
    cfg["folder_aliases"] = {}
    cfg["root"] = tmp
    a = Actions(cfg, AppIndex(tmp / "data"))
    a.learned_dir = tmp / "lib" / "learned"
    a.web_cfg = {"enabled": True, "timeout_s": 3, "sources": 3, "remember": True}
    a.brain = FakeBrain()
    a.knowledge = Knowledge(tmp / "data", [tmp / "lib"])
    a.knowledge.refresh()

    r = a.execute(Intent("lookup", {"query": "what is rhino", "scope": "any"}))
    check("web answer returned", r.ok and "NURBS" in r.text)
    check("web was asked once", fetched == ["what is rhino"])
    check("answer was remembered as a note", any(p.suffix == ".md" for p in (tmp / "lib" / "learned").glob("*")))
    settle(a.knowledge)
    fetched.clear()
    r = a.execute(Intent("lookup", {"query": "what is rhino", "scope": "any"}))
    check("second time it is answered from the library, offline", r.ok and not fetched)

    r = a.execute(Intent("lookup", {"query": "what do my notes say about the harbor cafe joint", "scope": "local"}))
    check("local question answered from notes and never goes online", not fetched)
    fetched.clear()
    r = a.execute(Intent("lookup", {"query": "what is my favourite colour", "scope": "any"}))
    check("'my' questions are forced local", not fetched and not r.ok)

    r = a.execute(Intent("lookup", {"query": "nothing known", "scope": "any"}))
    check("no web result is a polite failure", not r.ok)
    qf = tmp / "questions-for-claude.md"
    check("an unanswered question is written down for Claude", qf.exists() and "nothing known" in qf.read_text())
    a.execute(Intent("lookup", {"query": "nothing known", "scope": "any"}))
    check("the same question is not written twice", qf.read_text().count("nothing known") == 1)
    a.web_cfg["enabled"] = False
    fetched.clear()
    r = a.execute(Intent("lookup", {"query": "what is lumion", "scope": "any"}))
    check("web off: nothing leaves the PC", not r.ok and not fetched)
    a.web_cfg["enabled"] = True

    r = a.execute(Intent("study", {"query": "parametric facades"}))
    check("study writes notes", r.ok and any("parametric" in p.name.lower() for p in (tmp / "lib" / "learned").glob("*")))

    (tmp / "Fiverr").mkdir()
    (tmp / "Fiverr" / "brief.md").write_text("Gig brief: Grasshopper facade scripts.\n")
    r = a.execute(Intent("learn_folder", {"name": "fiverr"}))
    check("learn_folder registers the folder", r.ok and any(Path(p) == tmp / "Fiverr" for p in a.knowledge.folders()))

print(f"\n{fails} failure(s)")


def test_lookup():
    assert fails == 0
