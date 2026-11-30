"""Wake word: say "Odin" and he listens - no hotkey needed. Fully local.

How it stays cheap and private:
  * A volume check (energy VAD) runs on every audio block; nothing is transcribed while the room is quiet.
  * Only short utterances (<= wake_max_s) are transcribed, with the Whisper model that is already loaded, and
    at most `wake_max_per_min` times a minute. TV, music and long conversations are skipped without a transcript.
  * An utterance only counts if it STARTS with the name ("Odin, open Rhino"). Anything else is dropped at once:
    the audio lives in RAM for that one check, and the transcript is never logged or stored.
  * He cannot wake himself: listening is closed while he is busy and for a moment after he speaks.
"""
from __future__ import annotations

import logging
import queue
import threading
import time
from collections import deque

import numpy as np
from PySide6.QtCore import QObject, Signal

from .voice import BLOCK, SR, _pick_device
from .wakeword import NAME, Segmenter, is_wake

log = logging.getLogger("odin.wake")


class WakeListener(QObject):
    triggered = Signal(str, object, float)  # text after the name ('' if only called), the audio it came from, Whisper confidence

    def __init__(self, cfg: dict, stt, gate):
        super().__init__()
        v = cfg["voice"]
        self.mic = v["mic"]
        self.stt = stt
        self.gate = gate  # callable -> True when it is OK to listen (ODIN idle and quiet)
        self.silence_s = float(v.get("wake_silence_s", 0.6))
        self.max_s = float(v.get("wake_max_s", 5.0))
        self.per_min = int(v.get("wake_max_per_min", 10))
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._stamps: deque = deque()
        self._seg = Segmenter(self.silence_s, self.max_s)

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._stop.is_set()

    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="wake", daemon=True)
        self._thread.start()
        log.info("wake word on (say '%s' first; max %.0fs, %d checks/min)", NAME, self.max_s, self.per_min)

    def stop(self) -> None:
        if self._thread is not None:
            self._stop.set()
            self._thread.join(timeout=2)
            log.info("wake word off")

    # ------------------------------------------------------------------ thread
    def _run(self) -> None:
        import sounddevice as sd
        warned = False
        while not self._stop.is_set():
            if not self.gate():
                time.sleep(0.15)  # mic stays closed while he is busy
                continue
            try:
                self._listen(sd)
                warned = False
            except Exception as e:  # noqa: BLE001
                if not warned:
                    log.warning("wake listener could not use the microphone: %s", e)
                    warned = True
                time.sleep(5)

    def _listen(self, sd) -> None:
        q: queue.Queue = queue.Queue()
        self._seg = Segmenter(self.silence_s, self.max_s)  # fresh state after every pause

        def cb(indata, frames, t, status):  # noqa: ARG001
            q.put(indata[:, 0].copy())

        with sd.InputStream(samplerate=SR, channels=1, dtype="float32", blocksize=BLOCK,
                            device=_pick_device(sd, self.mic), callback=cb):
            while not self._stop.is_set() and self.gate():
                try:
                    blk = q.get(timeout=0.3)
                except queue.Empty:
                    continue
                audio = self._seg.feed(blk)
                if audio is not None:
                    self._check(audio)
                    if not self.gate():
                        return

    def _check(self, audio: np.ndarray) -> None:
        now = time.time()
        while self._stamps and now - self._stamps[0] > 60:
            self._stamps.popleft()
        if len(self._stamps) >= self.per_min:
            return  # busy room: stop spending CPU
        self._stamps.append(now)
        text, conf = self.stt.transcribe(audio, quiet=True, with_conf=True)  # never logged
        ok, rest = is_wake(text)
        if ok:
            log.info("wake word heard%s", " (with a command)" if rest else "")
            self.triggered.emit(rest, audio if rest else None, conf)
