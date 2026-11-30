"""Sentence splitter for streamed speech.   python tests/test_speech.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from odin.godvoice import split_sentences  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f"   got {got!r} want {want!r}"))
    fails += 0 if ok else 1


check("one sentence stays whole", split_sentences("I am here, boss."), ["I am here, boss."])
check("two sentences split", split_sentences("The hour is 12:09 PM. The realm is sound."), ["The hour is 12:09 PM.", "The realm is sound."])
check("short fragment merges forward", split_sentences("Yes. It is done."), ["Yes. It is done."])
check("file names with dots are not split", split_sentences("The newest is plan.dwg, in Projects. Say open it."), ["The newest is plan.dwg, in Projects. Say open it."])
check("three sentences", len(split_sentences("I found 3 files. The newest is plan.dwg, in Projects. Say open it, and it shall open.")), 3)
check("empty", split_sentences(""), [])
check("no punctuation", split_sentences("I am here"), ["I am here"])
print(f"\n{fails} failure(s)")
sys.exit(1 if fails else 0)
