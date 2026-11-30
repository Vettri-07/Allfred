"""Check ODIN's real Speaker end to end: speaks two lines, then proves barge-in (stop mid-sentence) works.
    .venv\\Scripts\\python.exe tools\\speaker_check.py"""
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from odin import config  # noqa: E402
from odin.tts import Speaker  # noqa: E402

app = QApplication([])
sp = Speaker(config.load())
print("engine:", f"kokoro/{sp.god.voice}" if sp.god else "windows fallback", flush=True)


def run(text: str, interrupt_after: float | None = None) -> float:
    loop = QEventLoop()
    done = {"t": None}
    t0 = time.time()
    sp.finished.connect(lambda: (done.__setitem__("t", time.time() - t0), loop.quit()))
    if interrupt_after is not None:
        QTimer.singleShot(int(interrupt_after * 1000), sp.stop)
    sp.say(text)
    QTimer.singleShot(25000, loop.quit)
    loop.exec()
    sp.finished.disconnect()
    return done["t"] if done["t"] is not None else -1.0


for line in ("The hour is 12:09 PM. The realm is sound.", "I am here, boss."):
    print(f"  {run(line):5.1f}s  (say -> finished)  {line}", flush=True)
t = run("Your words were lost to me. Say them again, and I shall listen with great patience.", interrupt_after=3.0)
print(f"  {t:5.1f}s  barge-in at 3.0s -> stopped {'OK' if 2.5 < t < 4.5 else 'LATE/FAILED'}", flush=True)
print("speaker check done")
