"""Live check on Windows: open Notepad and Calculator through ODIN's own actions, close them by voice-style names, verify."""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from odin import config, winctl, fuzzy
from odin.actions import Actions
from odin.appindex import AppIndex
from odin.brain import Intent, route_rules

cfg = config.load()
apps = AppIndex(cfg["paths"]["data_dir"], cfg["apps"]["browser"], cfg["apps"].get("browser_path", ""))
apps.refresh()
a = Actions(cfg, apps)


def titles(word):
    return [w["title"] for w in winctl.list_windows() if word in (w["title"] + w["exe"]).lower()]


for spoken, word in (("notepad", "notepad"), ("calculator", "calc")):
    print("---", spoken)
    print("before:", len(titles(word)))
    print("open :", a.execute(route_rules(f"open {spoken}")).text)
    time.sleep(3)
    print("running:", titles(word))
    print("close:", a.execute(route_rules("close it")).text)
    time.sleep(2)
    print("after :", titles(word))
print("--- closing something that is not open")
print(a.execute(route_rules("close photoshop")).text)
