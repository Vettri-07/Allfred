"""End-to-end health check on THIS computer. Run with the project's venv:
    .venv\\Scripts\\python.exe tools\\selftest.py
Checks: Ollama + model, app index, Whisper (using a Windows-voice-generated sentence), mic level, hotkey, brain round-trip."""
import re
import ctypes
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

from odin import config  # noqa: E402
from odin.appindex import AppIndex  # noqa: E402
from odin.brain import Brain  # noqa: E402
from odin.voice import SR, STT  # noqa: E402

cfg = config.load()
results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(("PASS  " if ok else "FAIL  ") + name + (f"  - {detail}" if detail else ""))


# 1. Ollama
brain = Brain(cfg)
ok, info = brain.ping()
check("Ollama reachable + model present", ok, f"{cfg['brain']['model']} in [{info}]")

# 2. app index
idx = AppIndex(cfg["paths"]["data_dir"], cfg["apps"]["browser"], cfg["apps"]["browser_path"])
n = idx.refresh(force=True)
check("Start Menu app index", n > 5, f"{n} apps")
EXPECT = {"rhino": "Rhino 8", "notepad": "notepad", "revit": "Revit 2027", "autocad": "AutoCAD 2027 - English", "sketchup": "SketchUp 2024"}
for q, want in EXPECT.items():
    h = idx.find(q)
    check(f"find app {q!r}", bool(h) and h["name"] == want, f"-> {h and h['name']}")
be = idx.browser_exe()
print(f"      browser '{cfg['apps']['browser']}' -> {be or 'not found (default browser will be used)'}")

# 3. Whisper end-to-end with a Windows-synthesised sentence (no human needed)
phrase = "open notepad and take a note that the render is finished"
wav = Path(tempfile.gettempdir()) / "odin_selftest.wav"
ps = ("Add-Type -AssemblyName System.Speech; $s=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
      f"$s.SetOutputToWaveFile('{wav}'); $s.Speak('{phrase}'); $s.Dispose()")
subprocess.run(["powershell.exe", "-NoProfile", "-Command", ps], check=True, creationflags=0x08000000)
with wave.open(str(wav), "rb") as w:
    raw = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    src_sr = w.getframerate()
audio = np.interp(np.linspace(0, len(raw), int(len(raw) * SR / src_sr), endpoint=False), np.arange(len(raw)), raw).astype(np.float32)
t = time.time()
text = STT(cfg).transcribe(audio)
dt = time.time() - t
words = set(phrase.split())
hit = len(words & set(text.lower().replace(".", "").replace(",", "").split()))
check("Whisper transcribes speech", hit >= 7, f"{dt:.1f}s -> {text!r}")

# 3b. whole chain with no human: Windows voice -> Whisper -> brain -> action
from odin.actions import Actions  # noqa: E402

phrase2 = "Odin, what time is it"
wav2 = Path(tempfile.gettempdir()) / "odin_selftest2.wav"
subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                "Add-Type -AssemblyName System.Speech; $s=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                f"$s.SetOutputToWaveFile('{wav2}'); $s.Speak('{phrase2}'); $s.Dispose()"], check=True, creationflags=0x08000000)
with wave.open(str(wav2), "rb") as w:
    raw2 = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    sr2 = w.getframerate()
aud2 = np.interp(np.linspace(0, len(raw2), int(len(raw2) * SR / sr2), endpoint=False), np.arange(len(raw2)), raw2).astype(np.float32)
heard = STT(cfg).transcribe(aud2)
intent = brain.decide(heard)
res = Actions(cfg, idx).execute(intent)
check("End to end: speech -> Whisper -> router -> action", intent.action == "time" and re.search(r"\d{1,2}:\d{2}", res.text), f"{heard!r} -> {intent.action} -> {res.text!r}")

# 4. mic
try:
    import sounddevice as sd
    from odin.voice import _pick_device
    dev = _pick_device(sd, cfg["voice"]["mic"])
    rec = sd.rec(int(SR * 1.0), samplerate=SR, channels=1, dtype="float32", device=dev)
    sd.wait()
    rms = float(np.sqrt(np.mean(rec ** 2)))
    name = sd.query_devices(dev if dev is not None else sd.default.device[0])["name"]
    check("Microphone opens", True, f"{name}, ambient level {rms:.4f}")
    print("      (a level of exactly 0.0000 would mean Windows is blocking mic access for desktop apps)")
except Exception as e:  # noqa: BLE001
    check("Microphone opens", False, repr(e))

# 5. hotkey free?
from odin.hotkey import parse  # noqa: E402
u = ctypes.windll.user32
free = []
for combo in [cfg["voice"]["hotkey"], *cfg["voice"]["hotkey_fallbacks"]]:
    mods, vk = parse(combo)
    if u.RegisterHotKey(None, 99, mods | 0x4000, vk):
        u.UnregisterHotKey(None, 99)
        free.append(combo)
check("At least one hotkey is free", bool(free), f"free: {free}; primary {cfg['voice']['hotkey']} {'free' if cfg['voice']['hotkey'] in free else 'TAKEN (old AutoHotkey script from C:\\\\JARVIS?)'}")

# 6. brain round trip through the LLM
t = time.time()
it = brain.decide("explain in one sentence what a Origami pattern is")
check("LLM answers", it.source == "llm" and bool(it.say), f"{time.time() - t:.1f}s -> {it.action}: {it.say!r}")
it = brain.decide("what is the biggest planet")
print(f"      second call: {it.action}: {it.say!r}")

print(f"\n{sum(results)}/{len(results)} checks passed")
sys.exit(0 if all(results) else 1)
