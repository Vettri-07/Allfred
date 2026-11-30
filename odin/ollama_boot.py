"""Makes sure Ollama is up, and sees ODIN's models, before ODIN talks to it. Stdlib only; never raises.

Why: after a reboot the Ollama tray app can start its server on the default models folder, so it lists no models even
though they exist on E:. ODIN then has no brain. Here we notice that and start Ollama's own server on the right folder.
"""
import json
import logging
import os
import subprocess
import time
import urllib.request

log = logging.getLogger("odin.ollama")
NO_WINDOW = 0x08000000
EXE_CANDIDATES = [
    os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe"),
    r"C:\Program Files\Ollama\ollama.exe",
]


def _models(url: str) -> list[str] | None:
    """Model names the server reports, or None if it does not answer."""
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/api/tags", timeout=3) as r:
            return [m.get("name", "") for m in json.loads(r.read()).get("models", [])]
    except Exception:
        return None


def _models_dir() -> str:
    d = os.environ.get("OLLAMA_MODELS", "")
    if d:
        return d
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            return str(winreg.QueryValueEx(k, "OLLAMA_MODELS")[0])
    except Exception:
        return ""


def ensure(cfg: dict, wait_s: float = 45.0) -> str:
    """Returns a short status line for the log. Blocks up to wait_s; run it in a thread."""
    url = cfg["brain"].get("url", "http://127.0.0.1:11434")
    want = cfg["brain"].get("model", "")
    have = _models(url)
    if have is not None and (not want or want in have):
        return "ollama ready"
    exe = next((p for p in EXE_CANDIDATES if os.path.exists(p)), "")
    if not exe:
        return "ollama not found; install it or start it by hand"
    env = dict(os.environ)
    d = _models_dir()
    if d:
        env["OLLAMA_MODELS"] = d
    if have is not None:   # it is running but cannot see the model: wrong models folder, so restart it on the right one
        for name in ("ollama app.exe", "ollama.exe"):
            subprocess.run(["taskkill", "/IM", name, "/F"], capture_output=True, creationflags=NO_WINDOW)
        time.sleep(2)
    subprocess.Popen([exe, "serve"], env=env, creationflags=NO_WINDOW | 0x00000008, close_fds=True)
    end = time.time() + wait_s
    while time.time() < end:
        time.sleep(1.5)
        have = _models(url)
        if have is not None and (not want or want in have):
            return f"ollama started on {d or 'default folder'}"
    return "ollama did not come up with the model in time"