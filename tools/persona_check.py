import sys, time
sys.path.insert(0, r"E:\ODIN")
from odin import config
from odin.brain import Brain

cfg = config.load()
b = Brain(cfg)
b.warm()
for q in ["tell me a joke", "i am tired today", "what is rhino", "open rhino", "who are you", "i am stressed, my deadline is tomorrow", "set a timer for ten minutes"]:
    t = time.time()
    i = b._llm(q)
    print(f"[{time.time()-t:.1f}s] {q!r} -> action={i.action} say={i.say!r}")
