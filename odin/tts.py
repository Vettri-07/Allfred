"""ODIN's voice output. Fully offline.

Primary:  Kokoro neural voice with the 'Allfather' treatment (odin/godvoice.py), CPU only.
Fallback: Windows voices through Qt (Ravi / Heera via winrt) if Kokoro is missing or fails.
"""
from __future__ import annotations

import logging
import queue
import threading

from PySide6.QtCore import QObject, QTimer, Signal

log = logging.getLogger("odin.tts")


class Speaker(QObject):
    started = Signal()
    finished = Signal()
    _begin = Signal(int)   # worker thread -> main thread: audio is ready and playing
    _end = Signal(int)     # worker thread -> main thread: playback finished
    _failed = Signal(int, str)  # worker thread -> main thread: Kokoro failed, use the fallback

    def __init__(self, cfg: dict):
        super().__init__()
        v = cfg["voice"]
        self.enabled = bool(v["speak"])
        self._busy = False
        self._gen = 0
        self.god = None
        self._fallback = QTimer(self)
        self._fallback.setSingleShot(True)
        self._fallback.timeout.connect(self._done)
        self._watchdog = QTimer(self)
        self._watchdog.setSingleShot(True)
        self._watchdog.timeout.connect(self._done)
        self.tts = None
        self._begin.connect(self._on_begin)
        self._end.connect(self._on_end)
        self._failed.connect(self._on_failed)
        if not self.enabled:
            return

        engine = (v.get("tts_engine") or "").strip()
        if engine == "kokoro":
            try:
                from .godvoice import GodVoice
                gv = GodVoice(cfg["paths"]["data_dir"] / "models" / "kokoro",
                              voice=v.get("kokoro_voice", "bm_lewis"), speed=float(v.get("kokoro_speed", 0.95)),
                              pitch=float(v.get("god_pitch", 0.90)), bass=float(v.get("god_bass", 0.35)),
                              reverb=float(v.get("god_reverb", 0.20)), volume=float(v.get("tts_volume", 1.0)))
                if gv.ready:
                    self.god = gv
                    threading.Thread(target=self._prewarm, daemon=True).start()
                else:
                    log.warning("Kokoro model files not found in %s - using the Windows voice", gv.model_dir)
            except Exception as e:  # noqa: BLE001
                log.warning("Kokoro unavailable (%s) - using the Windows voice", e)
            engine = "winrt"  # engine for the Qt fallback

        try:
            from PySide6.QtTextToSpeech import QTextToSpeech
            self._QTTS = QTextToSpeech
            if engine and engine in QTextToSpeech.availableEngines():
                self.tts = QTextToSpeech(engine, self)
            else:
                if engine:
                    log.warning("TTS engine %s not available, using default", engine)
                self.tts = QTextToSpeech(self)
            want = (v["tts_voice"] or "").lower()
            if want:
                for voice in self.tts.availableVoices():
                    if want in voice.name().lower():
                        self.tts.setVoice(voice)
                        break
            self.tts.setRate(float(v["tts_rate"]))
            self.tts.setPitch(float(v.get("tts_pitch", 0.0)))
            self.tts.setVolume(float(v["tts_volume"]))
            self.tts.stateChanged.connect(self._on_state)
            log.info("tts ready: primary=%s, fallback voice=%s",
                     f"kokoro/{self.god.voice}" if self.god else "windows", self.tts.voice().name())
        except Exception as e:  # noqa: BLE001
            log.warning("Windows TTS unavailable (%s)", e)
            self.tts = None
        if self.god is None and self.tts is None:
            log.warning("No voice available - Odin will only show text")

    # ------------------------------------------------------------------ api
    @property
    def available(self) -> bool:
        return self.enabled and (self.god is not None or self.tts is not None)

    def say(self, text: str) -> None:
        if not self.available:
            self._busy = True
            self.started.emit()
            self._fallback.start(1500)
            return
        self._gen += 1
        gen = self._gen
        if self.tts is not None:
            self.tts.stop()
        if self.god is not None:
            self.god.stop()
        self._busy = True
        self._watchdog.start(int((len(text) * 0.12 + 12) * 1000))  # safety net if an engine never reports done
        if self.god is not None:
            threading.Thread(target=self._kokoro_worker, args=(gen, text), daemon=True).start()
        else:
            self.started.emit()
            self.tts.say(text)

    def stop(self) -> None:
        self._gen += 1
        self._fallback.stop()
        if self.god is not None:
            self.god.stop()
        if self.tts is not None:
            self.tts.stop()
        self._done()

    # ------------------------------------------------------------------ kokoro
    def _prewarm(self) -> None:
        try:
            self.god.load()
            self.god.synth("I am here.")  # also warms the ONNX session and fills the cache
        except Exception as e:  # noqa: BLE001
            log.warning("Kokoro prewarm failed: %s", e)

    def _kokoro_worker(self, gen: int, text: str) -> None:
        """Speak sentence by sentence: the first starts as soon as it is ready while the rest is generated."""
        from .godvoice import split_sentences
        try:
            parts = split_sentences(text)
            q: queue.Queue = queue.Queue()

            def produce() -> None:
                try:
                    for s in parts:
                        if gen != self._gen:
                            return
                        q.put(self.god.synth(s))
                    q.put(None)
                except Exception as e:  # noqa: BLE001
                    q.put(e)

            threading.Thread(target=produce, daemon=True).start()
            first = True
            while True:
                item = q.get(timeout=60)
                if item is None:
                    break
                if isinstance(item, Exception):
                    raise item
                if gen != self._gen:  # superseded (barge-in or a newer reply)
                    return
                if first:
                    self._begin.emit(gen)
                    first = False
                self.god.play(item)
                if gen != self._gen:
                    return
            self._end.emit(gen)
        except Exception as e:  # noqa: BLE001
            log.exception("Kokoro speech failed")
            self._failed.emit(gen, f"{type(e).__name__}: {e}")

    def _on_begin(self, gen: int) -> None:
        if gen == self._gen:
            self.started.emit()

    def _on_end(self, gen: int) -> None:
        if gen == self._gen:
            self._done()

    def _on_failed(self, gen: int, why: str) -> None:
        if gen != self._gen:
            return
        log.warning("Kokoro failed (%s) - falling back to the Windows voice from now on", why)
        self.god = None
        self._done()

    # ------------------------------------------------------------------ qt fallback
    def _on_state(self, state) -> None:
        S = self._QTTS.State
        if state in (S.Ready, S.Error) and self._busy and self.god is None:
            self._done()

    def _done(self) -> None:
        self._watchdog.stop()
        if self._busy:
            self._busy = False
            self.finished.emit()
