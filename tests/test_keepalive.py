"""Timing logic of the Dia keep-alive.   python tests/test_keepalive.py"""
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from odin.launcher import KeepAlive, parse_times  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    print(("PASS  " if ok else "FAIL  ") + f"{name}: {got!r}" + ("" if ok else f"   (want {want!r})"))
    fails += 0 if ok else 1


class Clock:
    def __init__(self, hh, mm, day=29):
        self.t = datetime(2026, 11, day, hh, mm)

    def __call__(self):
        return self.t


def make(times, running=False, **extra):
    launched = []
    clock = Clock(9, 0)
    cfg = {"keepalive": {"enabled": True, "on_start": True, "times": times, **extra}}
    ka = KeepAlive(cfg, lambda: running, lambda: launched.append(1), clock)
    return ka, clock, launched


check("parse good + bad", parse_times(["14:13", "9:05", "25:00", "x", "11:37", "14:13"]), [(9, 5), (11, 37), (14, 13)])

ka, clock, launched = make(["11:37", "14:13"])
check("first tick = start", ka.tick(), "keepalive (start): started it")
check("nothing due at 09:01", (setattr(clock, "t", datetime(2026, 11, 29, 9, 1)), ka.tick())[1], None)
clock.t = datetime(2026, 11, 29, 11, 37)
check("fires at 11:37", ka.tick(), "keepalive (11:37): started it")
check("not twice the same minute", ka.tick(), None)
clock.t = datetime(2026, 11, 29, 11, 40)
check("not again 3 min later", ka.tick(), None)
clock.t = datetime(2026, 11, 29, 14, 20)
check("late (laptop asleep) within grace still fires", ka.tick(), "keepalive (14:13): started it")
clock.t = datetime(2026, 11, 29, 16, 0)
check("nothing later today", ka.tick(), None)
clock.t = datetime(2026, 11, 30, 11, 37)
check("fires again next day", ka.tick(), "keepalive (11:37): started it")
check("launch count", len(launched), 4)

ka, clock, launched = make(["11:37"])
ka.tick()
clock.t = datetime(2026, 11, 29, 11, 50)
check("beyond 10 min grace does not fire", ka.tick(), None)

ka, clock, launched = make(["11:37"], running=True)
check("already running is left alone", ka.tick(), "keepalive (start): already running, left alone")
check("and nothing was launched", launched, [])

ka, clock, launched = make(["11:37"], enabled=False)
check("disabled does nothing", ka.tick(), None)

ka, clock, launched = make([], on_start=False)
check("no start, no times: quiet", ka.tick(), None)

print("\nALL PASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
