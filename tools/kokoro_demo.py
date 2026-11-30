"""Audition ODIN's neural voice candidates (plays through your speakers, saves WAVs too).
    .venv\\Scripts\\python.exe tools\\kokoro_demo.py [voice ...]
With no arguments it plays the default shortlist."""
import sys
import time
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from odin.godvoice import GodVoice  # noqa: E402

OUT = ROOT / "data" / "render" / "voices"
OUT.mkdir(parents=True, exist_ok=True)

LINES = [
    "I am here, boss.",
    "The hour is 12:09 PM. The realm is sound.",
    "It shall be so. Rhino 8 opens.",
]
# (label, voice, speed, fx)
SHORTLIST = [
    ("1 George, plain", "bm_george", 0.92, dict(pitch=1.0, bass=0.0, reverb=0.0)),
    ("2 George, Allfather", "bm_george", 0.95, dict(pitch=0.90, bass=0.35, reverb=0.20)),
    ("3 Lewis, Allfather", "bm_lewis", 0.95, dict(pitch=0.90, bass=0.35, reverb=0.20)),
    ("4 Fable, Allfather", "bm_fable", 0.95, dict(pitch=0.90, bass=0.35, reverb=0.20)),
    ("5 George, deeper still", "bm_george", 1.00, dict(pitch=0.82, bass=0.45, reverb=0.25)),
]


def save(path: Path, a: np.ndarray, sr: int = 24000) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((np.clip(a, -1, 1) * 32767).astype("<i2").tobytes())


gv = GodVoice(ROOT / "data" / "models" / "kokoro")
assert gv.ready, "Kokoro model files missing in data/models/kokoro"
t0 = time.time()
have = gv.voices()
print(f"loaded in {time.time() - t0:.1f}s; british male voices: {[v for v in have if v.startswith('bm_')]}", flush=True)

for label, voice, speed, fx in SHORTLIST:
    if voice not in have:
        print(f"{label}: voice {voice} not in this build, skipped", flush=True)
        continue
    print(f"\n== {label} ==", flush=True)
    for i, line in enumerate(LINES):
        t = time.time()
        a = gv.synth(line, voice=voice, speed=speed, **fx)
        took = time.time() - t
        print(f"   synth {took:.1f}s for {len(a) / 24000:.1f}s of audio: {line}", flush=True)
        save(OUT / f"{label.split()[0]}_{voice}_{i}.wav", a)
        gv.play(a)
        time.sleep(0.4)
print("\nDone. WAV copies are in", OUT)
