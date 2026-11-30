"""Hear ODIN's candidate voices (speaks one short line with each).
    .venv\\Scripts\\python.exe tools\\voice_demo.py"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtTextToSpeech import QTextToSpeech  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

LINE = "At your command, boss. The realm is clear."
COMBOS = [("sapi", "David", -0.25, -0.1), ("winrt", "Ravi", -0.25, -0.1)]

app = QApplication([])
for engine, name, pitch, rate in COMBOS:
    t = QTextToSpeech(engine)
    voice = next((v for v in t.availableVoices() if name.lower() in v.name().lower()), None)
    if voice is None:
        print(f"{engine}/{name}: not installed")
        continue
    t.setVoice(voice)
    t.setPitch(pitch)
    t.setRate(rate)
    print(f"speaking with {engine} / {voice.name()}")
    loop = QEventLoop()
    seen = {"spoke": False}

    def on_state(s, loop=loop, seen=seen):
        if s in (QTextToSpeech.State.Speaking, QTextToSpeech.State.Synthesizing):
            seen["spoke"] = True
        elif s == QTextToSpeech.State.Ready and seen["spoke"]:
            loop.quit()

    t.stateChanged.connect(on_state)
    t.say(LINE)
    QTimer.singleShot(15000, loop.quit)
    loop.exec()
    print("  finished" if seen["spoke"] else "  (no speech state seen)")
