"""Time the brain with each model, separating load time from answer time.
    .venv\\Scripts\\python.exe tools\\bench_llm.py qwen3.5:4b gemma4:e2b"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from odin import config  # noqa: E402
from odin.brain import Brain  # noqa: E402

cfg = config.load()
QUESTIONS = [
    "explain in one sentence what a Origami pattern is",
    "what is the biggest planet",
    "write a one line greeting for an architect named the owner",
    "who painted the Mona Lisa",
]
for m in sys.argv[1:] or [cfg["brain"]["model"]]:
    cfg["brain"]["model"] = m
    b = Brain(cfg)
    t = time.time()
    b._post("/api/generate", {"model": m, "prompt": "", "keep_alive": "10m"}, timeout=240)
    print(f"{m}: model load {time.time() - t:.1f}s")
    for q in QUESTIONS:
        t = time.time()
        it = b.decide(q)
        print(f"  {time.time() - t:5.1f}s  [{it.action}] {it.say!r}")
