"""Double-click launcher (no console window). Uses the project's own venv's pythonw."""
import os
import sys
import threading

ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(ROOT)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def _ollama_in_background() -> None:   # ODIN's brain lives in Ollama: make sure it is up, without delaying ODIN
    try:
        import logging
        from odin import config, ollama_boot
        status = ollama_boot.ensure(config.load())
        logging.getLogger("odin.ollama").info(status)
    except Exception:
        pass


threading.Thread(target=_ollama_in_background, daemon=True, name="ollama-boot").start()

from odin.app import main  # noqa: E402

main()