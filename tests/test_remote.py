"""Phone control through a private Discord DM: who may command ODIN, what the phone may not do.   python tests/test_remote.py

Discord is faked here, so nothing touches the network.
"""
import io
import json
import sys
import tempfile
import urllib.error
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from odin.remote import EPOCH_MS, RateLimited, Remote, refusal_for, run_phone_command, snowflake_time  # noqa: E402
from odin.tiers import Approvals  # noqa: E402

fails = 0


def check(name, cond):
    global fails
    print(("PASS  " if cond else "FAIL  ") + name)
    fails += 0 if cond else 1


OWNER, BOT, STRANGER, DM = "111111111111111111", "222222222222222222", "333333333333333333", "999999999999999999"
NOW = 1_800_000_000.0                                  # a fixed "now" in epoch seconds


def sf(age_s: float, n: int) -> str:
    """A snowflake for a message created age_s seconds before NOW."""
    return str((int((NOW - age_s) * 1000) - EPOCH_MS) << 22 | n)


class FakeDiscord:
    def __init__(self):
        self.msgs: list[dict] = []
        self.sent: list[str] = []
        self.calls: list[tuple[str, str]] = []
        self.status = 200
        self.auth_seen = ""

    def add(self, age_s, n, author, text):
        self.msgs.append({"id": sf(age_s, n), "author": {"id": author, "bot": author == BOT}, "content": text})

    def __call__(self, req, timeout=10):
        path = req.full_url.split("/api/v10")[1]
        self.calls.append((req.get_method(), path))
        self.auth_seen = req.get_header("Authorization")
        if self.status != 200:
            body = io.BytesIO(json.dumps({"retry_after": 3.5}).encode())
            raise urllib.error.HTTPError(req.full_url, self.status, "err", {}, body)
        out = {}
        if path == "/users/@me/channels":
            out = {"id": DM}
        elif req.get_method() == "POST" and path.endswith("/messages"):
            self.sent.append(json.loads(req.data)["content"])
            out = {"id": "1"}
        elif "limit=1" in path:
            out = sorted(self.msgs, key=lambda m: -int(m["id"]))[:1]
        elif "after=" in path:
            after = int(path.split("after=")[1].split("&")[0])
            out = sorted((m for m in self.msgs if int(m["id"]) > after), key=lambda m: -int(m["id"]))
        data = json.dumps(out).encode()
        return NS(read=lambda: data, __enter__=lambda s: s, __exit__=lambda *a: False)


class Ctx:
    """urlopen-style context manager around the fake's reply."""
    def __init__(self, r): self.r = r
    def __enter__(self): return self.r
    def __exit__(self, *a): return False


def make(d, fake, owner=OWNER, token="TOKEN-XYZ", enabled=True, handler=None, root_token=True):
    d = Path(d)
    if root_token:
        (d / "secrets").mkdir(exist_ok=True)
        (d / "secrets" / "discord.token").write_text(token, encoding="utf-8")
    cfg = {"root": d, "paths": {"data_dir": d / "data"},
           "remote": {"enabled": enabled, "owner_id": owner, "token_file": "secrets/discord.token", "poll_s": 4, "max_age_min": 10}}
    got = []
    h = handler or (lambda t: (got.append(t), f"did: {t}")[1])
    r = Remote(cfg, h, opener=lambda req, timeout=10: Ctx(fake(req, timeout)), clock=lambda: NOW, sleep=lambda s: None)
    return r, got


# ---- snowflake maths
check("snowflake time round-trips", abs(snowflake_time(sf(30, 5)) - (NOW - 30)) < 0.01)

# ---- switched off / not configured
with tempfile.TemporaryDirectory() as d:
    f = FakeDiscord()
    check("off when [remote] enabled is false", not make(d, f, enabled=False)[0].enabled)
    check("off when the owner id is missing or not numeric", not make(d, f, owner="")[0].enabled and not make(d, f, owner="owner")[0].enabled)
with tempfile.TemporaryDirectory() as d:
    f = FakeDiscord()
    r, _ = make(d, f, root_token=False)
    check("off when there is no token file", not r.enabled)
    check("nothing is called while off", r.poll_once() == 0 and not f.calls)

# ---- first run starts from now, never replays old messages
with tempfile.TemporaryDirectory() as d:
    f = FakeDiscord()
    f.add(120, 1, OWNER, "open notepad")
    r, got = make(d, f)
    check("first poll runs nothing (old DMs are not replayed)", r.poll_once() == 0 and not got)
    check("the bot token goes out as an Authorization header", f.auth_seen == "Bot TOKEN-XYZ")
    f.add(5, 2, OWNER, "what time is it")
    check("an owner message after that is run", r.poll_once() == 1 and got == ["what time is it"])
    check("and the answer goes back to the DM", f.sent == ["did: what time is it"])
    check("it is not run twice", r.poll_once() == 0 and got == ["what time is it"])
    r2, got2 = make(d, f)
    check("a restart does not repeat it either", r2.poll_once() == 0 and not got2)

# ---- who may command him
with tempfile.TemporaryDirectory() as d:
    f = FakeDiscord()
    r, got = make(d, f)
    r.poll_once()
    f.add(5, 3, STRANGER, "close everything")
    f.add(4, 4, BOT, "ODIN is online")
    check("a stranger is ignored, silently", r.poll_once() == 0 and not got and not f.sent and r.ignored == 1)
    f.add(3, 5, OWNER, "")
    r.poll_once()
    check("an empty (picture-only) message gets 'text only'", f.sent == ["Text only, boss."] and not got)

# ---- stale messages
with tempfile.TemporaryDirectory() as d:
    f = FakeDiscord()
    r, got = make(d, f)
    r.poll_once()
    f.add(3600, 6, OWNER, "delete my files")
    r.poll_once()
    check("an hour-old message is not run", not got)
    check("and he is told why", len(f.sent) == 1 and "too old" in f.sent[0])

# ---- order: oldest first
with tempfile.TemporaryDirectory() as d:
    f = FakeDiscord()
    r, got = make(d, f)
    r.poll_once()
    f.add(5, 8, OWNER, "second")
    f.add(9, 7, OWNER, "first")
    r.poll_once()
    check("several messages run oldest first", got == ["first", "second"])

# ---- a crashing handler never kills the loop
with tempfile.TemporaryDirectory() as d:
    f = FakeDiscord()

    def boom(t):
        raise RuntimeError("x")
    r, _ = make(d, f, handler=boom)
    r.poll_once()
    f.add(3, 9, OWNER, "anything")
    check("a failing command is reported, not fatal", r.poll_once() == 1 and "Something broke" in f.sent[0])

# ---- Discord errors
with tempfile.TemporaryDirectory() as d:
    f = FakeDiscord()
    r, _ = make(d, f)
    f.status = 429
    try:
        r.poll_once()
        got429 = None
    except RateLimited as e:
        got429 = e.wait
    check("a rate limit is honoured (retry_after read)", got429 == 3.5)
with tempfile.TemporaryDirectory() as d:
    f = FakeDiscord()
    r, _ = make(d, f)
    f.status = 401
    try:
        r.poll_once()
    except Exception:  # noqa: BLE001
        pass
    check("a refused token switches the channel off for good", r.dead and not r.enabled)
with tempfile.TemporaryDirectory() as d:
    f = FakeDiscord()
    r, _ = make(d, f, enabled=False)
    check("send() does nothing while off", r.send("hi") is False and not f.sent)
with tempfile.TemporaryDirectory() as d:
    f = FakeDiscord()
    r, _ = make(d, f)
    r.send("x" * 5000)
    check("a long reply is cut to fit Discord", len(f.sent[0]) <= 1900)

# ---- what the phone may not say
for phrase, why in [
        ("my password is hunter2", "password"), ("the otp is 482913", "otp"), ("cvv 123", "cvv"),
        ("card number 4111 1111 1111 1111", "card"), ("here is my seed phrase", "seed"),
        ("pay my electricity bill", "pay"), ("please buy a laptop", "buy"), ("transfer 500 rupees to Sam", "transfer"),
        ("can you purchase the plugin", "purchase"), ("go and pay the rent", "go and pay"), ("make a payment to the vendor", "make a payment")]:
    check(f"refused before routing: {why}", refusal_for(phrase) is not None)
for phrase in ["remind me to pay rent tomorrow", "what is the time", "open notepad", "note buy milk", "how much disk space is left", "done 3"]:
    check(f"allowed: {phrase}", refusal_for(phrase) is None)


# ---- the phone command pipeline
class FakeBrain:
    def __init__(self, action):
        self.action, self.seen = action, []

    def decide(self, text):
        self.seen.append(text)
        return NS(action=self.action, args={})


def fake_actions(ap=None):
    ap = ap or Approvals()
    ran = []

    def execute(it):
        ran.append(it.action)
        if it.action == "forget":
            return NS(text=ap.ask("ask_once", "You ask me to forget a note.", lambda: NS(text="Forgotten.", ui=[])), ui=[])
        if it.action == "timer":
            return NS(text="Timer set.", ui=[("timer", 60, "tea"), ("quit",)])
        return NS(text=f"ok {it.action}", ui=[])

    def try_approval(text):
        r = ap.answer(text)
        if r is None:
            return None
        spoken, res = r
        return res if res is not None else NS(text=spoken or "Cancelled.", ui=[])

    return NS(approvals=ap, cfg={}, execute=execute, try_approval=try_approval, try_pending=lambda t: None, ran=ran)


a, b = fake_actions(), FakeBrain("time")
check("a free action runs and answers", run_phone_command("what time is it", a, b) == "ok time" and a.ran == ["time"])

a, b = fake_actions(), FakeBrain("time")
check("a secret never reaches the brain", "password" in run_phone_command("my password is hunter2", a, b) and not b.seen and not a.ran)
check("a payment order never reaches the brain", "Payments" in run_phone_command("pay the bill", a, b) and not b.seen and not a.ran)

a, b = fake_actions(), FakeBrain("pay")
msg = run_phone_command("settle that invoice", a, b)
check("a payment action found by the router is refused, not run", "Money" in msg and a.ran == [])
a, b = fake_actions(), FakeBrain("purchase")
check("so is a purchase", "Money" in run_phone_command("get me the licence", a, b) and a.ran == [])
a, b = fake_actions(), FakeBrain("enter_password")
check("and a password entry (tier never)", "Money" in run_phone_command("log me in", a, b) and a.ran == [])
a, b = fake_actions(), FakeBrain("quit")
check("ODIN will not quit from the phone", "quit" in run_phone_command("go away", a, b) and a.ran == [])

a, b = fake_actions(), FakeBrain("forget")
q = run_phone_command("forget the note about Sam", a, b)
check("a change asks first, on the phone", "Say yes" in q and a.approvals.pending())
check("yes on the phone confirms it", run_phone_command("yes", a, b) == "Forgotten.")
a, b = fake_actions(), FakeBrain("forget")
run_phone_command("forget the note about Sam", a, b)
check("no on the phone cancels it", run_phone_command("no", a, b) == "Then it is not done." and not a.approvals.pending())

a, b = fake_actions(), FakeBrain("time")
a.approvals.ask("ask_twice", "You ask for pay.", lambda: NS(text="PAID", ui=[]))
out = run_phone_command("yes", a, b)
check("a money question open at the laptop cannot be answered from the phone", "laptop" in out and "PAID" not in out)
check("and it is dropped, not left waiting", not a.approvals.pending())

a, b = fake_actions(), FakeBrain("timer")
sink = []
out = run_phone_command("timer one minute for tea", a, b, sink.append)
check("a timer from the phone reaches the app", sink == [("timer", 60, "tea")])
check("but a quit command in a result never does", ("quit",) not in sink)

check("blank text is handled", run_phone_command("   ", a, b) == "Text only, boss.")

# ---- the token is never in the settings file
cfg_src = (Path(__file__).resolve().parent.parent / "odin" / "config.py").read_text(encoding="utf-8")
check("the defaults keep no token, only the file path", '"token_file"' in cfg_src and "token\":" not in cfg_src.replace('"token_file"', ""))

print("\nFAILS:", fails)
sys.exit(1 if fails else 0)
