"""ODIN's neural voice: Kokoro (local, offline, CPU) plus a light 'Allfather' treatment.

Kokoro gives a natural British male voice. The treatment makes it vaster and older:
  * deepen   - resample down a little: lower pitch AND a larger-sounding vocal tract
  * bass     - blend in the low end (chest / weight)
  * reverb   - a faint stone-hall tail (not an echo; it should feel like space, not an effect)

No GPU is used (onnxruntime CPU), so Ollama and ComfyUI keep the card.
"""
from __future__ import annotations

import logging
import re
import threading
from collections import OrderedDict
from pathlib import Path

import numpy as np

log = logging.getLogger("odin.godvoice")

SR = 24000  # Kokoro's native sample rate


def split_sentences(text: str, min_chars: int = 14) -> list[str]:
    """Split a reply into sentences so the first can be spoken while the rest is still being generated.
    Fragments shorter than `min_chars` are merged into the next one, so he never speaks in choppy bursts."""
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", (text or "").strip()) if p.strip()]
    out: list[str] = []
    carry = ""
    for p in parts:
        cur = (carry + " " + p).strip() if carry else p
        if len(cur) < min_chars:
            carry = cur
            continue
        out.append(cur)
        carry = ""
    if carry:
        if out:
            out[-1] = out[-1] + " " + carry
        else:
            out.append(carry)
    return out or ([text.strip()] if text and text.strip() else [])


# ----------------------------------------------------------------- effects (numpy only)
def deepen(x: np.ndarray, factor: float) -> np.ndarray:
    """factor < 1 lowers pitch (and lengthens) by resampling. 0.90 is about -1.8 semitones."""
    if abs(factor - 1.0) < 1e-3:
        return x
    idx = np.arange(0, len(x) - 1, factor)
    return np.interp(idx, np.arange(len(x)), x).astype(np.float32)


def add_bass(x: np.ndarray, amount: float, sr: int = SR, cutoff: float = 220.0) -> np.ndarray:
    """Blend a low-passed copy back in (moving average ~ one-pole low-pass at `cutoff`)."""
    if amount <= 0:
        return x
    w = max(2, int(sr / (2 * cutoff)))
    c = np.cumsum(np.insert(x, 0, 0.0))
    lp = (c[w:] - c[:-w]) / w
    lp = np.concatenate([np.full(w // 2, lp[0]), lp, np.full(len(x) - len(lp) - w // 2, lp[-1])])[: len(x)]
    return (x + amount * lp).astype(np.float32)


def _impulse(sr: int, seconds: float, seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(sr * seconds)
    t = np.arange(n) / sr
    ir = rng.standard_normal(n) * np.exp(-t / (seconds / 4.5))
    # darken the tail: stone absorbs highs
    w = 24
    c = np.cumsum(np.insert(ir, 0, 0.0))
    ir = (c[w:] - c[:-w]) / w
    ir = np.concatenate([np.zeros(int(0.03 * sr)), ir])  # 30 ms pre-delay
    return (ir / np.sqrt(np.sum(ir ** 2))).astype(np.float32)


_IR: dict[tuple, np.ndarray] = {}


def add_reverb(x: np.ndarray, wet: float, seconds: float = 1.3, sr: int = SR) -> np.ndarray:
    """FFT convolution with a synthetic hall impulse. Appends the tail so it is not cut off."""
    if wet <= 0:
        return x
    key = (sr, seconds)
    ir = _IR.get(key)
    if ir is None:
        ir = _IR[key] = _impulse(sr, seconds)
    n = len(x) + len(ir)
    size = 1 << (n - 1).bit_length()
    y = np.fft.irfft(np.fft.rfft(x, size) * np.fft.rfft(ir, size), size)[:n]
    dry = np.concatenate([x, np.zeros(n - len(x), dtype=np.float32)])
    return (dry + wet * y * (np.std(x) / (np.std(y) + 1e-9))).astype(np.float32)


def trim_tail(x: np.ndarray, sr: int = SR, floor: float = 0.003) -> np.ndarray:
    idx = np.nonzero(np.abs(x) > floor)[0]
    if len(idx) == 0:
        return x
    return x[: min(len(x), idx[-1] + int(0.15 * sr))]


def treat(x: np.ndarray, *, pitch: float, bass: float, reverb: float, volume: float = 1.0) -> np.ndarray:
    x = deepen(x, pitch)
    x = add_bass(x, bass)
    x = add_reverb(x, reverb)
    x = trim_tail(x)
    peak = float(np.max(np.abs(x))) or 1.0
    return (x / peak * 0.92 * volume).astype(np.float32)


# ----------------------------------------------------------------- engine
class GodVoice:
    """Lazy Kokoro loader + synth + playback. Thread-safe; `speak()` blocks until done or stopped."""

    def __init__(self, model_dir: Path, voice: str = "bm_george", speed: float = 0.95,
                 pitch: float = 0.90, bass: float = 0.35, reverb: float = 0.20, volume: float = 1.0):
        self.model_dir = Path(model_dir)
        self.voice, self.speed = voice, speed
        self.pitch, self.bass, self.reverb, self.volume = pitch, bass, reverb, volume
        self._k = None
        self._load_lock = threading.Lock()
        self._cache: OrderedDict[tuple, np.ndarray] = OrderedDict()
        self._gen = 0  # bump to cancel playback

    # -- loading
    @property
    def ready(self) -> bool:
        return (self.model_dir / "kokoro-v1.0.onnx").exists() and (self.model_dir / "voices-v1.0.bin").exists()

    def load(self):
        with self._load_lock:
            if self._k is None:
                import onnxruntime as ort
                from kokoro_onnx import Kokoro
                so = ort.SessionOptions()
                so.intra_op_num_threads = 8  # 8 of 16 threads: faster than 4, leaves room for Whisper / the UI
                sess = ort.InferenceSession(str(self.model_dir / "kokoro-v1.0.onnx"), sess_options=so,
                                            providers=["CPUExecutionProvider"])
                self._k = Kokoro.from_session(sess, str(self.model_dir / "voices-v1.0.bin"))
                log.info("kokoro loaded (voice=%s)", self.voice)
        return self._k

    def voices(self) -> list[str]:
        return sorted(self.load().get_voices())

    # -- synth
    def synth(self, text: str, voice: str | None = None, speed: float | None = None, **fx) -> np.ndarray:
        voice = voice or self.voice
        speed = self.speed if speed is None else speed
        p = {"pitch": self.pitch, "bass": self.bass, "reverb": self.reverb, "volume": self.volume, **fx}
        key = (text, voice, speed, tuple(sorted(p.items())))
        hit = self._cache.get(key)
        if hit is not None:
            self._cache.move_to_end(key)
            return hit
        k = self.load()
        raw, sr = k.create(text, voice=voice, speed=speed, lang="en-gb")
        assert sr == SR, sr
        audio = treat(np.asarray(raw, dtype=np.float32), **p)
        self._cache[key] = audio
        if len(self._cache) > 40:
            self._cache.popitem(last=False)
        return audio

    # -- playback
    def play(self, audio: np.ndarray) -> None:
        import sounddevice as sd
        self._gen += 1
        gen = self._gen
        sd.play(audio, SR)
        # block until finished, or until stop() is called
        dur = len(audio) / SR
        waited = 0.0
        while waited < dur + 0.3 and gen == self._gen:
            sd.sleep(50)
            waited += 0.05

    def stop(self) -> None:
        self._gen += 1
        try:
            import sounddevice as sd
            sd.stop()
        except Exception:  # noqa: BLE001
            pass

    def speak(self, text: str) -> None:
        self.play(self.synth(text))
