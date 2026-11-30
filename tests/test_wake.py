"""Wake word tests: the name matcher and the utterance segmenter.   python tests/test_wake.py"""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

from odin.voice import BLOCK, SR  # noqa: E402
from odin.wakeword import Segmenter, is_wake  # noqa: E402

fails = 0


def check(name: str, cond: bool, extra: str = "") -> None:
    global fails
    print(("PASS  " if cond else "FAIL  ") + name + (f"   {extra}" if extra and not cond else ""))
    fails += 0 if cond else 1


# ---------------------------------------------------------------- the name
WAKE = [
    ("Odin.", ""), ("Odin", ""), ("Odin, open Rhino.", "open Rhino."), ("odin what time is it", "what time is it"),
    ("Hey Odin, set a timer for five minutes", "set a timer for five minutes"), ("Okay Odin.", ""),
    ("Oden, open notepad", "open notepad"), ("Auden open revit", "open revit"), ("O'Din, volume up", "volume up"),
    ("Odeen. Open downloads.", "Open downloads."), ("O Din open Rhino", "open Rhino"), ("Audin, what's the date", "what's the date"),
    ("ODIN!", ""), ("Odin - note that I need to call the site team", "note that I need to call the site team"),
]
for text, rest in WAKE:
    ok, got = is_wake(text)
    check(f"wakes: {text!r}", ok and got == rest, f"-> {ok}, {got!r} (want {rest!r})")

NOT_WAKE = [
    "", "   ", "Open Rhino.", "What time is it?", "My friend Odin said it was fine", "I told Odin to open it",
    "Owen, open the door", "Eden is in the kitchen", "Aiden what do you think", "Audi", "Okay.", "Hey, can you hear me",
    "Turn the volume up", "The odin protocol was first used", "Hello everyone and welcome back to the channel",
    "Thank you.", "Odd in the middle",
]
for text in NOT_WAKE:
    ok, _ = is_wake(text)
    check(f"ignores: {text!r}", not ok)

# ---------------------------------------------------------------- the segmenter
rng = np.random.default_rng(1)


def blocks(seconds: float, level: float):
    n = int(seconds * SR / BLOCK)
    for _ in range(n):
        yield (rng.standard_normal(BLOCK) * level).astype(np.float32)


def run(seg: Segmenter, plan) -> list:
    """plan = [(seconds, level), ...] -> list of finished utterance durations (s)"""
    out = []
    for secs, level in plan:
        for b in blocks(secs, level):
            a = seg.feed(b)
            if a is not None:
                out.append(len(a) / SR)
    return out


QUIET, SPEECH = 0.0015, 0.08
seg = Segmenter()
got = run(seg, [(1.0, QUIET), (0.9, SPEECH), (1.0, QUIET)])
check("one short utterance is returned", len(got) == 1 and 0.9 < got[0] < 2.3, f"{got}")

seg = Segmenter()
got = run(seg, [(1.0, QUIET), (1.0, SPEECH), (0.3, QUIET), (1.0, SPEECH), (1.0, QUIET)])
check("a 0.3 s pause does not split a sentence", len(got) == 1 and got[0] > 2.0, f"{got}")

seg = Segmenter()
got = run(seg, [(1.0, QUIET), (0.9, SPEECH), (1.0, QUIET), (0.9, SPEECH), (1.0, QUIET)])
check("two separate utterances come out separately", len(got) == 2, f"{got}")

seg = Segmenter(max_s=5.0)
got = run(seg, [(1.0, QUIET), (9.0, SPEECH), (1.0, QUIET)])
check("long speech (TV, conversation) is dropped, not transcribed", got == [], f"{got}")
check("...and its memory is freed", seg.frames == [])

seg = Segmenter()
got = run(seg, [(1.0, QUIET), (0.1, SPEECH), (1.0, QUIET)])
check("a 0.1 s click is ignored", got == [], f"{got}")

seg = Segmenter()
got = run(seg, [(3.0, QUIET)])
check("silence never produces anything", got == [])

seg = Segmenter()
run(seg, [(1.0, 0.0005)])
check("very quiet room: noise floor is clamped", seg.noise is not None and seg.noise >= 0.002 and seg.threshold >= 0.005)

print(f"\n{fails} failure(s)")
sys.exit(1 if fails else 0)
