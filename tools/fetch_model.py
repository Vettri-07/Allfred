"""Download the configured faster-whisper model into data/models (so the first command is instant)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from odin import config  # noqa: E402
from odin.voice import STT  # noqa: E402

cfg = config.load()
print(f"Fetching Whisper model '{cfg['voice']['whisper_model']}' into {cfg['paths']['data_dir'] / 'models'} ...")
STT(cfg).load()
print("Model ready.")
