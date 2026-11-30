"""Idle-app closer, guard, wellbeing.   python tests/test_upkeep.py"""
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from odin.upkeep import Guard, IdleTracker, Wellbeing  # noqa: E402

fails = 0


def check(name, cond):
    global fails
    print(("PASS  " if cond else "FAIL  ") + name)
    fails += 0 if cond else 1


def win(h, pid, exe, title):
    return {"hwnd": h, "pid": pid, "exe": exe, "title": title, "cls": "x"}


RH = win(1, 100, r"C:\Program Files\Rhino 8\System\Rhino.exe", "Harbor cafe - Rhino 8")
WD = win(2, 200, r"C:\Program Files\Microsoft Office\WINWORD.EXE", "Proposal - Word")
PY = win(3, 300, r"E:\ODIN\.venv\Scripts\pythonw.exe", "ODIN")
EX = win(4, 400, r"C:\Windows\explorer.exe", "Documents")
RN = win(5, 500, r"C:\Tools\Blender\blender.exe", "Rendering frame 12 - Blender")
wins = [RH, WD, PY, EX, RN]

T = 1_000_000.0
it = IdleTracker(idle_hours=5, tick_s=60)
logs = []
for i in range(0, 6 * 60 + 1):                          # six hours, one tick a minute, Word in the foreground
    it.observe(wins, fg_hwnd=2, now=T + i * 60, own={300})
cand = {c["name"]: c for c in it.candidates()}
check("rhino is idle 6 h -> candidate", "rhino" in cand and cand["rhino"]["hours"] > 5.9)
check("the app in the foreground is not", "winword" not in cand)
check("protected (explorer, python) skipped", "explorer" not in cand and "pythonw" not in cand)
check("a window titled 'Rendering' is not touched", "blender" not in cand)

closed = []
done = it.sweep("log", lambda p: False, lambda h: closed.append(h) or 1, logs.append)
check("log mode closes nothing", done == [] and closed == [] and any(l.startswith("WOULD CLOSE rhino") for l in logs))
logs.clear()
done = it.sweep("close", lambda p: True, lambda h: closed.append(h) or 1, logs.append)
check("a busy app is skipped even in close mode", done == [] and closed == [] and any(l.startswith("SKIP rhino") for l in logs))
done = it.sweep("close", lambda p: False, lambda h: closed.append(h) or 1, logs.append)
check("close mode sends WM_CLOSE to its windows only", done == ["rhino"] and closed == [[1]])
check("its clock restarts after closing", "rhino" not in {c["name"] for c in it.candidates()})

it2 = IdleTracker(idle_hours=5, tick_s=60)
for i in range(0, 4 * 60):
    it2.observe(wins, 2, T + i * 60)
it2.observe(wins, 2, T + 4 * 3600 + 9 * 3600)            # then the laptop slept for nine hours
check("sleep time does not count as idle", not any(c["name"] == "rhino" for c in it2.candidates()))

it3 = IdleTracker(idle_hours=5, tick_s=60)
for i in range(0, 6 * 60 + 1):
    it3.observe(wins, 2, T + i * 60)
it3.observe(wins, 1, T + 6 * 3600 + 60)                  # he clicks into Rhino
check("touching the app resets it", not any(c["name"] == "rhino" for c in it3.candidates()))

it4 = IdleTracker(idle_hours=5, protected=["WINWORD.EXE"], tick_s=60)
for i in range(0, 6 * 60 + 1):
    it4.observe(wins, 1, T + i * 60)
check("config protected list works (case, .exe)", "winword" not in {c["name"] for c in it4.candidates()})

GM = win(7, 700, r"D:\SteamLibrary\steamapps\common\Game\game.exe", "Some Game")
MY = win(8, 800, r"C:\Tools\MyThing\mything.exe", "My Thing")
it6 = IdleTracker(idle_hours=5, tick_s=60, protected_paths=[r"c:\tools\mything"])
for i in range(0, 6 * 60 + 1):
    it6.observe([GM, MY, RH, WD], fg_hwnd=2, now=T + i * 60)
c6 = {c["name"] for c in it6.candidates()}
check("a game under steamapps is never a candidate", "game" not in c6)
check("a configured protected folder works", "mything" not in c6)
check("ranking also skips protected folders", all(n not in ("game", "mything") for n, _ in it6.ranking(10, 0.1)))
check("a normal idle app still is a candidate", "rhino" in c6)
it7 = IdleTracker(idle_hours=5, protected=["Dia", "Spotify", "WhatsApp.Root", "chrome"], tick_s=60)
DIA = win(9, 900, r"C:\Users\x\AppData\Local\Microsoft\WindowsApps\Dia.exe", "Dia")
SP = win(10, 1000, r"C:\Program Files\WindowsApps\SpotifyAB.SpotifyMusic\Spotify.exe", "Spotify Premium")
WA = win(11, 1100, r"C:\Program Files\WindowsApps\WhatsApp\WhatsApp.Root.exe", "WhatsApp")
for i in range(0, 6 * 60 + 1):
    it7.observe([DIA, SP, WA, RH, WD], fg_hwnd=2, now=T + i * 60)
c7 = {c["name"] for c in it7.candidates()}
check("browser, music and chat stay protected by name", not ({"dia", "spotify", "whatsapp.root"} & c7) and "rhino" in c7)

it5 = IdleTracker(idle_hours=0.01, tick_s=60, max_per_sweep=1)
for i in range(0, 30):
    it5.observe([RH, WD], 99, T + i * 60)
n = []
check("max closes per sweep", len(it5.sweep("close", lambda p: False, lambda h: n.append(h) or 1, lambda s: None)) == 1)

# ---- guard
calls = {"n": 0}
def probe():
    calls["n"] += 1
    return ["Drive E has only 6 percent free"]
g = Guard({"disk": probe, "bad": lambda: 1 / 0}, cooldown_h=6)
check("guard reports a new alert and survives a broken probe", g.check(0) == ["Drive E has only 6 percent free"])
check("same alert is quiet inside the cooldown", g.check(3600) == [])
check("and returns after it", g.check(7 * 3600) == ["Drive E has only 6 percent free"])
check("history keeps them for the morning report", len(g.history) == 2)

# ---- wellbeing
base = datetime(2026, 11, 28, 15, 0)
clk = {"t": base}
wb = Wellbeing({"wellbeing": {"water_min": 120, "eyes_min": 60, "stand_min": 90}}, clock=lambda: clk["t"])
keys = []
for i in range(0, 300):                                   # five hours of steady work, active every minute
    clk["t"] = base + timedelta(minutes=i)
    k = wb.tick(user_idle_s=5)
    if k:
        keys.append((i, k))
check("eyes nudge first, at about an hour", keys and keys[0][1] == "eyes" and 58 <= keys[0][0] <= 62)
check("a stand-up break arrives", any(k == "stand" for _, k in keys))
check("water arrives", any(k == "water" for _, k in keys))
check("nudges are never closer than 20 minutes", all(b[0] - a[0] >= 20 for a, b in zip(keys, keys[1:])))
check("not a flood", len(keys) <= 8)

wb2 = Wellbeing(clock=lambda: clk["t"])
wb2.snooze(120)
out = []
for i in range(0, 200):
    clk["t"] = base + timedelta(minutes=i)
    out.append(wb2.tick(5))
check("snooze silences it for the window", not any(out[:119]))

wb3 = Wellbeing(clock=lambda: clk["t"])
res = []
for i in range(0, 200):
    clk["t"] = base + timedelta(minutes=i)
    res.append(wb3.tick(user_idle_s=900))                 # away from the keyboard the whole time
check("never nags when he is away", not any(res))

wb4 = Wellbeing({"wellbeing": {"enabled": False}}, clock=lambda: clk["t"])
clk["t"] = datetime(2026, 11, 29, 2, 0)
check("can be switched off", wb4.tick(5) is None)
a = Wellbeing(clock=lambda: clk["t"])
clk["t"] = datetime(2026, 11, 29, 2, 5)
first = a.tick(5)
clk["t"] = datetime(2026, 11, 29, 2, 40)
second = a.tick(5)
check("late word comes once a night, at the keyboard", first == "late" and second is None and a.late_done == "2026-11-29")

print(f"\n{fails} failure(s)")
sys.exit(1 if fails else 0)
