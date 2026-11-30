"""ODIN on/off switch for a taskbar or desktop shortcut.

Click once: if ODIN is not running it starts, if it is running it is dismissed.
Only ever touches ODIN's own process (the one started from run_odin.pyw). Stdlib only, no console window.
"""
import ctypes
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PYW = os.path.join(ROOT, ".venv", "Scripts", "pythonw.exe")
LAUNCH = os.path.join(ROOT, "run_odin.pyw")
MUTEX = "Local\\OdinCompanion_v1"
NO_WINDOW = 0x08000000
DETACHED = 0x00000008


def tell(text: str) -> None:
    try:
        ctypes.windll.user32.MessageBoxTimeoutW(0, text, "ODIN", 0x40, 0, 2500)   # info box that closes itself
    except Exception:
        pass


def running() -> bool:
    h = ctypes.windll.kernel32.OpenMutexW(0x00100000, False, MUTEX)   # SYNCHRONIZE
    if h:
        ctypes.windll.kernel32.CloseHandle(h)
        return True
    return False


def odin_pids() -> list[int]:
    ps = ("Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe'\" | "
          "Where-Object { $_.CommandLine -like '*run_odin.pyw*' } | ForEach-Object { $_.ProcessId }")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                         creationflags=NO_WINDOW, timeout=20).stdout
    return [int(x) for x in out.split() if x.isdigit()]


def main() -> int:
    if running():
        pids = odin_pids()
        for pid in pids:
            subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, creationflags=NO_WINDOW)
        tell("ODIN is dismissed." if pids else "ODIN seems to be running but I could not find it to stop.")
        return 0
    subprocess.Popen([PYW, LAUNCH], cwd=ROOT, creationflags=DETACHED | NO_WINDOW, close_fds=True)
    tell("ODIN is waking. Give him a few seconds.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
