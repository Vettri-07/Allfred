"""The pure logic behind the wake word (no Qt, no audio devices, so it can be tested anywhere):
  * is_wake()  - does an utterance START with the name "Odin"?
  * Segmenter  - cuts a stream of 30 ms mic blocks into whole utterances using a volume check.
"""
from __future__ import annotations

import difflib
import re
from collections import deque

import numpy as np

from .voice import BLOCK, SR

NAME = "odin"
KNOWN = {"odin", "oden", "odeen", "o'din", "auden", "audin", "odyn", "odinn", "oding", "odin's"}
FILLERS = {"hey", "hi", "hello", "ok", "okay", "yo", "dear"}
_WORD = re.compile(r"[A-Za-z][A-Za-z']*")


def is_wake(text: str) -> tuple[bool, str]:
    """Does `text` start with ODIN's name? Returns (True, what_came_after) or (False, '').
    Tolerant of how Whisper mishears the name, strict about position: it must be the first word
    (after an optional 'hey/ok')."""
    t = (text or "").strip()
    if not t:
        return False, ""
    words = list(_WORD.finditer(t))
    i = 0
    while i < len(words) and i < 1 and words[i].group(0).lower() in FILLERS:
        i += 1
    if i >= len(words):
        return False, ""
    w = words[i].group(0).lower().strip("'")
    end = words[i].end()
    if w == "o" and i + 1 < len(words) and words[i + 1].group(0).lower() in {"din", "dinn", "den"}:
        end = words[i + 1].end()  # "O Din"
        ok = True
    else:
        ok = w in KNOWN or (len(w) <= 6 and difflib.SequenceMatcher(None, w, NAME).ratio() >= 0.74)
    if not ok:
        return False, ""
    rest = t[end:].lstrip(" ,.:;!?-—–")
    return True, rest.strip()


class Segmenter:
    """Turns a stream of 30 ms blocks into whole utterances. Pure numpy, no I/O (so it can be tested)."""

    def __init__(self, silence_s: float = 0.6, max_s: float = 5.0, min_s: float = 0.2):
        self.silence_s, self.max_s, self.min_s = silence_s, max_s, min_s
        self.noise: float | None = None
        self._calib: list[float] = []
        self._pre: deque = deque(maxlen=10)
        self._reset()

    def _reset(self) -> None:
        self.started = False
        self.too_long = False
        self.frames: list = []
        self.silence = 0.0
        self.dur = 0.0
        self.loud_s = 0.0  # time actually above the threshold (pre-roll padding does not count)

    @property
    def threshold(self) -> float:
        return max((self.noise or 0.002) * 3.5, 0.005)

    def feed(self, blk: np.ndarray) -> np.ndarray | None:
        rms = float(np.sqrt(np.mean(blk ** 2)))
        if self.noise is None:  # learn the room's noise floor first (~0.5 s)
            self._calib.append(rms)
            self._pre.append(blk)
            if len(self._calib) >= 17:
                self.noise = max(float(np.median(self._calib)), 0.002)
            return None
        loud = rms > self.threshold
        if not self.started:
            self._pre.append(blk)
            if loud:
                self.started = True
                self.frames = list(self._pre)
                self.dur = len(self.frames) * BLOCK / SR
                self.silence = 0.0
                self.loud_s = BLOCK / SR
            else:  # slowly follow the room's noise floor
                self.noise = max(0.98 * self.noise + 0.02 * rms, 0.002)
            return None
        self.dur += BLOCK / SR
        self.silence = 0.0 if loud else self.silence + BLOCK / SR
        if loud:
            self.loud_s += BLOCK / SR
        if not self.too_long:
            self.frames.append(blk)
            if self.dur > self.max_s:  # too long to be "Odin, <command>": drop it, free the memory
                self.too_long = True
                self.frames = []
        if self.silence >= self.silence_s:
            audio = None if self.too_long or self.loud_s < self.min_s else np.concatenate(self.frames)
            self._reset()
            return audio
        return None


