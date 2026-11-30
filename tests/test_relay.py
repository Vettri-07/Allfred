"""Relay channel: what the owner types in #claude-tasks is queued for Claude.   python tests/test_relay.py   (Discord is faked)"""
import io
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from odin.remote import EPOCH_MS, Remote, run_relay  # noqa: E402
from odin.tasks import Tasks  # noqa: E402

fails = 0


def check(name, cond):
    global fails
    print(("PASS  " if cond else "FAIL  ") + name)
    fails += 0 if cond else 1


OWNER, CH = "111111111111111111", "777777777777777701"
NOW = 1_800_000_000.0


def sf(age_s, n):
    return str((int((NOW - age_s) * 1000) - EPOCH_MS) << 22 | n)


with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    ts = Tasks(d, d / "tasks-for-claude.md")
    r1 = run_relay("Please redo the Fiverr gig 3 description", ts)
    check("relay queues a task for Claude", "Passed to Claude" in r1 and ts.for_claude()[0]["title"].startswith("Please redo"))
    check("reply names the number", f"Number {ts.for_claude()[0]['id']}" in r1)
    n = len(ts.for_claude())
    check("secret-looking text is refused, not queued", "Do not send" in run_relay("my password is hunter2", ts) and len(ts.for_claude()) == n)
    check("empty text", run_relay("   ", ts) == "Text only, boss.")
    long = run_relay("x" * 500, ts)
    rec = ts.for_claude()[-1]
    check("long text kept (title cut, detail holds the rest)", len(rec["title"]) <= 200 and len(rec["detail"]) > 100 and "Passed to Claude" in long)

    (d / "secrets").mkdir()
    (d / "secrets" / "discord.token").write_text("tok", encoding="utf-8")
    cfg = {"root": d, "paths": {"data_dir": d}, "remote": {"enabled": True, "owner_id": OWNER, "listen": ["claude-tasks"], "relay": ["claude-tasks"]}}
    posts = []
    msgs = [{"id": sf(30, 1), "author": {"id": OWNER, "bot": False}, "content": "what should I name the new gig?"}]

    def opener(req, timeout=10):
        path = req.full_url.split("/api/v10")[1]
        if req.get_method() == "POST":
            posts.append(json.loads(req.data)["content"])
            return io.BytesIO(b'{"id":"1"}')
        return io.BytesIO(json.dumps(msgs if "after=" in path else []).encode())

    class Resp(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): return False

    r = Remote(cfg, lambda t: "BRAIN:" + t, opener=lambda req, timeout=10: Resp(opener(req).read()), clock=lambda: NOW)
    check("relay channel recognised by name", "claudetasks" in r.relay)
    r.relay_handler = lambda t: "RELAY:" + t
    st = r.store.load()
    st["ch"][CH] = sf(100, 0)
    r.store.save(st)
    r._poll_channel(CH, CH, relay=True)
    check("relay channel message goes to the relay handler", posts and posts[-1] == "RELAY:what should I name the new gig?")
    st = r.store.load()
    st["ch"][CH] = sf(100, 0)
    r.store.save(st)
    r._poll_channel(CH, CH, relay=False)
    check("a normal channel still goes to ODIN's brain", posts[-1] == "BRAIN:what should I name the new gig?")

from odin.remote import run_relay as _rr, refusal_for as _rf
class _T:
    def add(self, t, d=""):
        self.t = t
        return {"id": 9}
_t = _T()
_msg = "check on the job board <#1234567890123456789> do we have anything"
check("a channel mention is not mistaken for a card number", _rf(_msg) is None)
check("relay queues it without the id", _rr(_msg, _t).startswith("Passed to Claude") and "1234567890" not in _t.t)
check("a real card number is still refused", _rr("my card number is 4111 1111 1111 1111", _t).startswith("That looks like"))
from odin.brain import route_rules as _rr2
for _ph in ("check on cad crowd and let me know do we have anyhting", "so check of today and let me know what you got cad crowd",
            "yea i asked you to check for work in cad crowd and what we can apply for", "add a task everyday and check for work in cad crowd"):
    _it = _rr2(_ph)
    check("work hunting goes to Claude: " + _ph[:30], _it is not None and _it.action == "delegate")
check("opening the site still opens it", (_rr2("open cad crowd") or type("x", (), {"action": ""})).action != "delegate")
print(f"\n{fails} failure(s)")
sys.exit(1 if fails else 0)

