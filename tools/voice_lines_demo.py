"""Hear ODIN's lines at three delivery settings.   .venv\\Scripts\\python.exe tools\\voice_lines_demo.py"""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtTextToSpeech import QTextToSpeech
from PySide6.QtWidgets import QApplication

LINES = ["I am here, boss.",
         "The hour is 12:09 PM. The realm is sound.",
         "It shall be so. Rhino 8 opens.",
         "Your words were lost to me. Say them again."]
PRESETS = [("A  steady", -0.30, -0.15), ("B  deep and slow", -0.55, -0.30), ("C  deepest, very slow", -0.80, -0.40)]

app = QApplication([])
t = QTextToSpeech("winrt")
t.setVoice(next(v for v in t.availableVoices() if "ravi" in v.name().lower()))
for label, pitch, rate in PRESETS:
    t.setPitch(pitch); t.setRate(rate)
    print("Preset", label, flush=True)
    for line in LINES:
        loop = QEventLoop(); seen = {"s": False}
        def on_state(s, loop=loop, seen=seen):
            if s in (QTextToSpeech.State.Speaking, QTextToSpeech.State.Synthesizing): seen["s"] = True
            elif s == QTextToSpeech.State.Ready and seen["s"]: loop.quit()
        t.stateChanged.connect(on_state)
        t.say(line); QTimer.singleShot(12000, loop.quit); loop.exec()
        t.stateChanged.disconnect(on_state)
        QTimer.singleShot(500, loop.quit); loop.exec()
