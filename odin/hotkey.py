"""Global hotkey via the Win32 RegisterHotKey API (no extra packages, works over full-screen apps)."""
from __future__ import annotations

import ctypes
import logging
import threading
from ctypes import wintypes

from PySide6.QtCore import QObject, Signal

log = logging.getLogger("odin.hotkey")

MODS = {"alt": 0x1, "ctrl": 0x2, "control": 0x2, "shift": 0x4, "win": 0x8}
KEYS = {"space": 0x20, "tab": 0x09, "enter": 0x0D, "esc": 0x1B, "backspace": 0x08}
KEYS.update({f"f{i}": 0x6F + i for i in range(1, 13)})
KEYS.update({chr(c): c for c in range(ord("a"), ord("z") + 1)})
KEYS.update({str(d): 0x30 + d for d in range(10)})
WM_HOTKEY, WM_QUIT, MOD_NOREPEAT = 0x0312, 0x0012, 0x4000


def parse(combo: str) -> tuple[int, int]:
    mods, vk = 0, 0
    for part in combo.lower().replace(" ", "").split("+"):
        if part in MODS:
            mods |= MODS[part]
        elif part in KEYS:
            vk = KEYS[part]
        else:
            raise ValueError(f"unknown key '{part}' in hotkey '{combo}'")
    if not vk:
        raise ValueError(f"no key in hotkey '{combo}'")
    return mods, vk


class Hotkey(QObject):
    triggered = Signal()
    registered = Signal(str)
    failed = Signal(str)

    def __init__(self, combos: list[str]):
        super().__init__()
        self.combos = combos
        self.active = ""
        self._tid = 0
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="hotkey", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._tid:
            ctypes.windll.user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)

    def _run(self) -> None:
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        self._tid = kernel32.GetCurrentThreadId()
        for combo in self.combos:
            try:
                mods, vk = parse(combo)
            except ValueError as e:
                log.error("%s", e)
                continue
            if user32.RegisterHotKey(None, 1, mods | MOD_NOREPEAT, vk):
                self.active = combo
                break
            log.warning("hotkey %s is already used by another program", combo)
        if not self.active:
            self.failed.emit("none of " + ", ".join(self.combos) + " could be registered.")
            return
        log.info("hotkey %s registered", self.active)
        self.registered.emit(self.active)
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                self.triggered.emit()
        user32.UnregisterHotKey(None, 1)
