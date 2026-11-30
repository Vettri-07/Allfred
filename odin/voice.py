"""Microphone capture (energy VAD) + local speech-to-text (faster-whisper on CPU)."""
from __future__ import annotations

import logging
import queue
import threading
import time
from collections import deque
from pathlib import Path

import numpy as np

log = logging.getLogger("odin.voice")

SR = 16000
BLOCK = int(SR * 0.03)  # 30 ms

VOCAB_HINT = "Odin, Rhino, Grasshopper, Revit, AutoCAD, SketchUp, Twinmotion, Lumion, Enscape, Photoshop, Fiverr, Upwork, LinkedIn, Ollama, ComfyUI."
HALLUCINATIONS = {"you", "thank you", "thank you.", "thanks for watching", "thanks for watching!", ".", "bye", "bye."}


def _pick_device(sd, name_part: str):
    """Return an input device index (on the default host API) matching name_part, or None for the Windows default."""
    if not name_part:
        return None
    try:
        host = sd.query_hostapis(sd.default.hostapi)["name"]
        for i, d in enumerate(sd.query_devices()):
            if d["max_input_channels"] > 0 and name_part.lower() in d["name"].lower():
                if sd.query_hostapis(d["hostapi"])["name"] == host:
                    return i
    except Exception as e:  # noqa: BLE001
        log.warning("mic lookup failed: %s", e)
    log.warning("mic '%s' not found, using default", name_part)
    return None


class Recorder:
    def __init__(self, cfg: dict):
        v = cfg["voice"]
        self.mic = v["mic"]
        self.silence_s = float(v["silence_s"])
        self.max_s = float(v["max_record_s"])
        self.no_speech_s = float(v["no_speech_timeout_s"])

    def record(self, finish: threading.Event, cancel: threading.Event, on_level=lambda x: None, wait_s: float | None = None) -> np.ndarray | None:
        """Block until the user finishes a sentence. Returns float32 mono 16 kHz audio, or None.
        wait_s overrides how long to wait for him to start speaking (used for follow-ups)."""
        import sounddevice as sd
        q: queue.Queue = queue.Queue()

        def cb(indata, frames, t, status):  # noqa: ARG001
            q.put(indata[:, 0].copy())

        dev = _pick_device(sd, self.mic)
        pre: deque = deque(maxlen=10)
        frames: list = []
        calib: list = []
        noise = None
        started = False
        silence = 0.0
        peak = 0.02
        t0 = time.time()
        wait = float(wait_s) if wait_s else self.no_speech_s
        with sd.InputStream(samplerate=SR, channels=1, dtype="float32", blocksize=BLOCK, device=dev, callback=cb):
            while not cancel.is_set():
                try:
                    blk = q.get(timeout=0.5)
                except queue.Empty:
                    continue
                rms = float(np.sqrt(np.mean(blk ** 2)))
                peak = max(peak * 0.995, rms, 0.01)
                on_level(min(1.0, rms / peak))
                el = time.time() - t0
                if el < 0.35:  # learn the room's noise floor
                    calib.append(rms)
                    pre.append(blk)
                    continue
                if noise is None:
                    noise = max(float(np.median(calib)) if calib else 0.002, 0.002)
                thresh = max(noise * 3.5, 0.005)
                loud = rms > thresh
                if not started:
                    pre.append(blk)
                    if loud:
                        started = True
                        frames = list(pre)
                        silence = 0.0
                    elif finish.is_set() or el > wait:
                        return None
                else:
                    frames.append(blk)
                    silence = 0.0 if loud else silence + BLOCK / SR
                    if silence >= self.silence_s or el > self.max_s or finish.is_set():
                        break
        if cancel.is_set() or not frames:
            return None
        audio = np.concatenate(frames)
        if len(audio) < SR * 0.4:
            return None
        return audio


class STT:
    def __init__(self, cfg: dict, name: str | None = None):
        v = cfg["voice"]
        self.name = name or v["whisper_model"]
        self.device = v["whisper_device"]
        self.compute = v["whisper_compute"]
        self.dir = Path(cfg["paths"]["data_dir"]) / "models"
        self._model = None
        self._lock = threading.Lock()
        self._run_lock = threading.Lock()  # one transcription at a time (hotkey path and wake listener share this model)

    def load(self):
        with self._lock:
            if self._model is None:
                from faster_whisper import WhisperModel
                t = time.time()
                kw = dict(device=self.device, compute_type=self.compute, download_root=str(self.dir))
                try:  # already downloaded -> never touch the network at startup
                    self._model = WhisperModel(self.name, local_files_only=True, **kw)
                except Exception:  # noqa: BLE001
                    self._model = WhisperModel(self.name, **kw)
                log.info("whisper %s loaded in %.1fs", self.name, time.time() - t)
        return self._model

    def transcribe(self, audio: np.ndarray, quiet: bool = False, with_conf: bool = False):
        """quiet=True is for the always-on wake listener: the transcript is never logged.
        with_conf=True returns (text, confidence) where confidence is Whisper's mean log-probability
        (about -0.2 = sure, below -0.5 = unsure)."""
        model = self.load()
        t = time.time()
        with self._run_lock:
            segs, _ = model.transcribe(
                audio, language="en", beam_size=1, vad_filter=True,
                vad_parameters={"min_silence_duration_ms": 500}, condition_on_previous_text=False,
                initial_prompt=VOCAB_HINT,
            )
            parts, lps = [], []
            for s in segs:
                if s.no_speech_prob > 0.6 and s.avg_logprob < -1.0:
                    continue
                parts.append(s.text.strip())
                lps.append(s.avg_logprob)
        text = " ".join(parts).strip()
        conf = float(np.mean(lps)) if lps else -9.0
        if not quiet:
            log.info("stt[%s] %.1fs conf %.2f: %r", self.name, time.time() - t, conf, text)
        if text.lower().strip(" .!") in {h.strip(" .!") for h in HALLUCINATIONS} and len(audio) < SR * 1.5:
            text, conf = "", -9.0
        return (text, conf) if with_conf else text
