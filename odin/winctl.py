"""Windows window helpers: list the visible app windows, and ask them to close.

Closing is polite: WM_CLOSE is the same as clicking the X, so an app with unsaved work (Rhino, Word) asks
the owner to save first. Nothing is ever force-killed.
"""
from __future__ import annotations

import ctypes
import logging
import os

log = logging.getLogger("odin.winctl")

WM_CLOSE = 0x0010
GW_OWNER = 4
DWMWA_CLOAKED = 14


def list_windows() -> list[dict]:
    """Visible, unowned, titled top-level windows -> [{hwnd, pid, title, exe, cls}]."""
    import psutil
    from ctypes import wintypes

    u32 = ctypes.windll.user32
    dwm = ctypes.windll.dwmapi
    out: list[dict] = []
    exe_cache: dict[int, str] = {}

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _lp):
        try:
            if not u32.IsWindowVisible(hwnd) or u32.GetWindow(hwnd, GW_OWNER):
                return True
            n = u32.GetWindowTextLengthW(hwnd)
            if n <= 0:
                return True
            cloaked = ctypes.c_int(0)
            dwm.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
            if cloaked.value:
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            u32.GetWindowTextW(hwnd, buf, n + 1)
            cls = ctypes.create_unicode_buffer(256)
            u32.GetClassNameW(hwnd, cls, 256)
            pid = wintypes.DWORD(0)
            u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            p = pid.value
            if p not in exe_cache:
                try:
                    exe_cache[p] = psutil.Process(p).exe()
                except Exception:  # noqa: BLE001
                    exe_cache[p] = ""
            out.append({"hwnd": int(hwnd), "pid": p, "title": buf.value, "exe": exe_cache[p], "cls": cls.value})
        except Exception:  # noqa: BLE001
            pass
        return True

    u32.EnumWindows(cb, 0)
    return out


def own_pids() -> set[int]:
    """ODIN's own process and its parent (the venv launcher stub) - never closed.
    Programs ODIN opened are children of it, but those are exactly what the owner may ask to close."""
    import psutil
    me = psutil.Process(os.getpid())
    pids = {me.pid}
    try:
        pids.add(me.parent().pid)
    except Exception:  # noqa: BLE001
        pass
    return pids


def close_windows(hwnds: list[int]) -> int:
    u32 = ctypes.windll.user32
    n = 0
    for h in hwnds:
        if u32.PostMessageW(h, WM_CLOSE, 0, 0):
            n += 1
    return n


def foreground_title() -> str:
    u32 = ctypes.windll.user32
    h = u32.GetForegroundWindow()
    n = u32.GetWindowTextLengthW(h)
    buf = ctypes.create_unicode_buffer(n + 1)
    u32.GetWindowTextW(h, buf, n + 1)
    return buf.value


_CALC_VK = {"+": 0x6B, "-": 0x6D, "*": 0x6A, "/": 0x6F, ".": 0x6E}


def type_into_calculator(expr: str, wait_s: float = 4.0) -> bool:
    """Type a plain arithmetic expression (digits and + - * / .) into the Calculator window and press Enter.
    Only types while the FOREGROUND window is Calculator - never into anything else. True if it was typed."""
    import re
    import time
    if not re.fullmatch(r"[0-9+\-*/.]+", expr or ""):
        return False
    u32 = ctypes.windll.user32
    t0 = time.time()
    while "calculator" not in foreground_title().lower():
        if time.time() - t0 > wait_s:
            return False
        time.sleep(0.15)
    time.sleep(0.4)

    def tap(vk: int) -> None:
        u32.keybd_event(vk, 0, 0, 0)
        u32.keybd_event(vk, 0, 2, 0)
        time.sleep(0.04)

    tap(0x1B)  # Esc = clear
    for ch in expr:
        if "calculator" not in foreground_title().lower():
            return False
        tap(0x30 + int(ch) if ch.isdigit() else _CALC_VK[ch])
    tap(0x0D)  # Enter
    return True


def foreground_hwnd() -> int:
    return int(ctypes.windll.user32.GetForegroundWindow() or 0)


def user_idle_seconds() -> float:
    """Seconds since the owner last touched the keyboard or mouse."""
    from ctypes import wintypes

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    li = LASTINPUTINFO()
    li.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li)):
        return 0.0
    return max(0.0, (ctypes.windll.kernel32.GetTickCount() - li.dwTime) / 1000.0)


def foreground_process_name() -> str:
    """Lower-case exe name of the window in front, e.g. 'dia.exe' ('' if unknown)."""
    try:
        import psutil
        pid = ctypes.c_ulong(0)
        ctypes.windll.user32.GetWindowThreadProcessId(foreground_hwnd(), ctypes.byref(pid))
        return psutil.Process(pid.value).name().lower()
    except Exception:  # noqa: BLE001
        return ""


def _send_text(text: str) -> None:
    """Type text into the front window as Unicode key events (does not touch the clipboard)."""
    from ctypes import wintypes

    class _KI(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class _MI(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class _U(ctypes.Union):
        _fields_ = [("ki", _KI), ("mi", _MI)]

    class _IN(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    for ch in text:
        for flags in (0x0004, 0x0004 | 0x0002):  # KEYEVENTF_UNICODE down, then up
            ev = _IN(1, _U(ki=_KI(0, ord(ch), flags, 0, 0)))
            ctypes.windll.user32.SendInput(1, ctypes.byref(ev), ctypes.sizeof(_IN))


def open_url_in_front_app(url: str, proc_name: str, wait_s: float = 8.0) -> bool:
    """For a browser that drops the address when launched (Dia, a Store app): once it is in front, open a new tab
    (Ctrl+T), type the address and press Enter. Types ONLY while that browser is the front window - never elsewhere."""
    import time
    u32 = ctypes.windll.user32
    want = proc_name.lower()
    t0 = time.time()
    while foreground_process_name() != want:
        if time.time() - t0 > wait_s:
            return False
        time.sleep(0.15)
    time.sleep(0.5)

    def tap(*vks: int) -> None:
        for vk in vks:
            u32.keybd_event(vk, 0, 0, 0)
        for vk in reversed(vks):
            u32.keybd_event(vk, 0, 2, 0)
        time.sleep(0.15)

    tap(0x11, 0x54)  # Ctrl+T
    time.sleep(0.7)
    if foreground_process_name() != want:
        return False
    _send_text(url)
    time.sleep(0.5)
    if foreground_process_name() != want:
        return False
    tap(0x0D)  # Enter
    return True
