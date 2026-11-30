"""_open_url: a Store browser (Dia) is opened, then the address is typed in; a normal browser gets the URL as an argument.
python tests/test_openurl.py"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from odin import actions as A, config  # noqa: E402
from odin.actions import Actions  # noqa: E402
from odin.appindex import AppIndex  # noqa: E402

fails = 0


def check(name: str, cond: bool) -> None:
    global fails
    print(("PASS  " if cond else "FAIL  ") + name)
    fails += 0 if cond else 1


with tempfile.TemporaryDirectory() as d:
    tmp = Path(d).resolve()
    (tmp / "data").mkdir()
    cfg = config.load()
    cfg["paths"]["data_dir"] = tmp / "data"
    cfg["folder_aliases"] = {}
    act = Actions(cfg, AppIndex(tmp / "data"))
    popen_calls: list = []
    typed: list = []
    A.subprocess.Popen = lambda cmd, **k: popen_calls.append(list(cmd))  # type: ignore[assignment]
    A.os.path.exists = lambda p: True  # type: ignore[assignment]
    url = "https://www.google.com/search?q=Alfred"

    act.apps.browser_exe = lambda: r"C:\Users\x\AppData\Local\Microsoft\WindowsApps\Dia.exe"  # type: ignore[method-assign]
    A.winctl.open_url_in_front_app = lambda u, n, wait_s=8.0: typed.append((u, n)) or True  # type: ignore[assignment]
    check("store browser: opened without the url", act._open_url(url) and popen_calls == [[act.apps.browser_exe()]])
    check("store browser: url typed in", typed == [(url, "Dia.exe")])

    popen_calls.clear(); typed.clear()
    A.winctl.open_url_in_front_app = lambda u, n, wait_s=8.0: False  # type: ignore[assignment]
    check("typing fails: falls back to the plain launch", act._open_url(url) and popen_calls[-1] == [act.apps.browser_exe(), url])

    popen_calls.clear()
    act.apps.browser_exe = lambda: r"C:\Program Files\Browser\b.exe"  # type: ignore[method-assign]
    check("normal browser: url as argument", act._open_url(url) and popen_calls == [[r"C:\Program Files\Browser\b.exe", url]])

print("FAILS:", fails)
sys.exit(1 if fails else 0)
