"""When must the accurate Whisper model double-check the fast one?   python tests/test_fast.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from odin.brain import needs_precise  # noqa: E402

fails = 0
CASES = [
    ("open Rhino", -0.20, False), ("what time is it", -0.30, False), ("volume up", -0.25, False),
    ("tell me something wise", -0.30, False), ("set a timer for five minutes", -0.20, False),
    ("open Rhino", -0.80, True), ("", -0.20, True), ("open Rhino", -9.0, True),
    ("note that I need to call the site team", -0.20, True),
    ("search the web for revit families", -0.20, True),
    ("find my files about the harbor cafe", -0.20, True),
]
for text, conf, want in CASES:
    got = needs_precise(text, conf)
    ok = got == want
    print(("PASS  " if ok else "FAIL  ") + f"{text!r} conf {conf} -> {got}" + ("" if ok else f" (want {want})"))
    fails += 0 if ok else 1
print(f"\n{fails} failure(s)")
sys.exit(1 if fails else 0)
