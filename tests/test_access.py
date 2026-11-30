"""Folder access with allow_all_drives: everything on internal drives except the deny list.   python tests/test_access.py"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from odin import config  # noqa: E402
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


with tempfile.TemporaryDirectory() as d:
    tmp = Path(d).resolve()
    drive = tmp / "F"                      # stands for an internal drive
    for sub in ("Architecture/Harbor Cafe/drawings", "Windows/System32", "Users/me/AppData/Local", "Users/me/.ssh", "$Recycle.Bin/x"):
        (drive / sub).mkdir(parents=True)
    (drive / "Architecture" / "Harbor Cafe" / "plan_final.dwg").write_text("x")
    (drive / "Users/me/.ssh/id_rsa").write_text("secret")
    other = tmp / "usb"                    # not an internal drive
    (other / "stuff").mkdir(parents=True)
    (tmp / "data").mkdir()

    cfg = config.load()
    cfg["paths"]["allowed_folders"] = []
    cfg["paths"]["allow_all_drives"] = True
    cfg["paths"]["deny_folders"] = [drive / "Windows", drive / "Users/me/AppData", drive / "Users/me/.ssh"]
    cfg["paths"]["data_dir"] = tmp / "data"
    cfg["folder_aliases"] = {}
    a = Actions(cfg, AppIndex(tmp / "data"))
    a.drive_roots = [drive]                # pretend F: is the only internal drive
    a.search_roots = [drive]

    check("a folder deep on an internal drive is allowed", a.is_allowed(drive / "Architecture" / "Harbor Cafe" / "drawings"))
    check("Windows folder is denied", not a.is_allowed(drive / "Windows" / "System32"))
    check("AppData is denied", not a.is_allowed(drive / "Users/me/AppData/Local"))
    check(".ssh is denied", not a.is_allowed(drive / "Users/me/.ssh"))
    check("Recycle Bin is denied", not a.is_allowed(drive / "$Recycle.Bin" / "x"))
    check("a path on a non-internal drive is refused", not a.is_allowed(other / "stuff"))

    calls.clear()
    r = a.execute(Intent("open_folder", {"name": "harbor cafe"}))
    check("'harbor cafe' is found on the drive by name", r.ok and calls and calls[0].endswith("Harbor Cafe"))
    calls.clear()
    r = a.execute(Intent("open_folder", {"name": "system32"}))
    check("'system32' is not found (denied folders are not even indexed)", not r.ok and not calls)
    r = a.execute(Intent("open_folder", {"name": str(drive / "Windows")}))
    check("typing a denied path directly is refused", not r.ok and not calls)

    r = a.execute(Intent("find_files", {"query": "plan final"}))
    check("find_files searches the whole drive", r.ok and a.last_results and a.last_results[0].name == "plan_final.dwg")
    r = a.execute(Intent("find_files", {"query": "id rsa"}))
    check("find_files never looks inside denied folders", not r.ok)

print(f"\n{fails} failure(s)")


def test_access():
    assert fails == 0


if __name__ == "__main__":
    sys.exit(1 if fails else 0)
