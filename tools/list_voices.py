"""List every text-to-speech voice Qt can use on this PC, so you can pick one for config.toml (tts_voice).
    .venv\\Scripts\\python.exe tools\\list_voices.py"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtTextToSpeech import QTextToSpeech  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])
for engine in QTextToSpeech.availableEngines():
    t = QTextToSpeech(engine)
    print(f"engine: {engine}")
    for v in t.availableVoices():
        print(f"   {v.name():40s} {v.locale().name():8s} {v.gender().name}")
