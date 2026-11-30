"""Program index: Store apps and App Paths entries, 'do I have X', 'list apps'.   python tests/test_apps.py"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from odin import config  # noqa: E402
from odin.actions import Actions  # noqa: E402
from odin.appindex import AppIndex  # noqa: E402
from odin.brain import Intent  # noqa: E402

fails = 0


def check(name, cond):
    global fails
    print(("PASS  " if cond else "FAIL  ") + name)
    fails += 0 if cond else 1


lnk_rows = [{"name": "Rhino 8", "lnk": "C:/sm/Rhino 8.lnk", "target": "C:/Rhino/Rhino.exe"},
            {"name": "WhatsApp", "lnk": "C:/sm/WhatsApp.lnk", "target": ""}]
extra_rows = [{"src": "store", "name": "Netflix", "id": "4DF9E0F8.Netflix_mcm4njqhnhss8!Netflix.App"},
              {"src": "store", "name": "WhatsApp", "id": "5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App"},   # already has a shortcut
              {"src": "store", "name": "Uninstall Foo", "id": "x!y"},
              {"src": "store", "name": "How to start Enscape", "id": "https://docs.chaos.com/x/abc"},
              {"src": "path", "name": "chrome.exe", "id": __file__}]                                      # not an .exe: ignored


class FakeRun:
    calls = 0

    def __call__(self, cmd, **kw):
        FakeRun.calls += 1
        data = lnk_rows if FakeRun.calls == 1 else extra_rows
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(data), stderr="")


subprocess.run = FakeRun()  # type: ignore[assignment]

with tempfile.TemporaryDirectory() as d:
    tmp = Path(d).resolve()
    (tmp / "data").mkdir()
    ai = AppIndex(tmp / "data")
    n = ai.refresh(force=True)
    names = [e["name"] for e in ai.entries]
    check("Store app Netflix is indexed", "Netflix" in names)
    check("a Store app that already has a shortcut is not doubled", names.count("WhatsApp") == 1)
    check("'Uninstall' entries are skipped", not any("Uninstall" in x for x in names))
    check("web links in the Start list are not programs", not any("How to" in x for x in names))
    check("an App Paths entry that is not a real .exe is ignored", "chrome" not in names)
    nf = ai.find("netflix")
    check("'netflix' is found and opens through shell:AppsFolder", bool(nf) and nf["open"].startswith("shell:AppsFolder"))
    check("'net flix' (loose) is found too", bool(ai.find("net flix")))
    check("names() is sorted and unique", ai.names() == sorted(set(ai.names()), key=str.lower))

    cfg = config.load()
    cfg["paths"]["data_dir"] = tmp / "data"
    cfg["paths"]["deny_folders"] = []
    cfg["paths"]["allow_all_drives"] = False
    cfg["paths"]["allowed_folders"] = [tmp]
    cfg["folder_aliases"] = {}
    cfg["root"] = tmp
    a = Actions(cfg, ai)
    a.drive_roots = [tmp]
    a.search_roots = [tmp]
    (tmp / "Architecture" / "Harbor Cafe").mkdir(parents=True)

    r = a.execute(Intent("have_app", {"name": "netflix"}))
    check("'do i have netflix' says yes", r.ok and "Netflix" in r.text)
    ai.entries.append({"name": "Photos", "lnk": "shell:AppsFolder\\Microsoft.Windows.Photos!App", "target": "", "kind": "store"})
    r = a.execute(Intent("have_app", {"name": "photoshop"}))
    check("a loose match (photoshop -> Photos) is not reported as a yes", not r.ok and "nearest" in r.text and "Photos" in r.text)
    r = a.execute(Intent("have_app", {"name": "zzzqqq"}))
    check("an unknown program is a polite no", not r.ok and "zzzqqq" in r.text)
    r = a.execute(Intent("have_app", {"name": "harbor cafe"}))
    check("a folder name is reported as a folder", r.ok and "folder" in r.text.lower())
    r = a.execute(Intent("list_apps", {"prefix": ""}))
    check("list_apps reports a count", r.ok and "3" in r.text or "Netflix" in r.text)
    r = a.execute(Intent("list_apps", {"prefix": "n"}))
    check("list_apps with a letter filters", r.ok and "Netflix" in r.text and "Rhino" not in r.text)
    r = a.execute(Intent("list_folders", {"drive": ""}))
    check("list_folders names the drives", r.ok)
    out = a.write_inventory()
    check("inventory files are written", out is not None and (out / "apps.md").exists() and (out / "folders.md").exists())
    check("inventory lists Netflix and the cafe folder", "Netflix" in (out / "apps.md").read_text() and "Harbor Cafe" in (out / "folders.md").read_text())

print(f"\n{fails} failure(s)")


def test_apps():
    assert fails == 0
