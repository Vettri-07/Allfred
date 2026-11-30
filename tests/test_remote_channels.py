"""ODIN HQ channels: routed posts (with a fall-back to the DM) and orders typed in a listened channel.
python tests/test_remote_channels.py     (Discord is faked: nothing touches the network)
"""
import io
import json
import sys
import tempfile
import urllib.error
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from odin.remote import EPOCH_MS, Remote  # noqa: E402

fails = 0


def check(name, cond):
    global fails
    print(("PASS  " if cond else "FAIL  ") + name)
    fails += 0 if cond else 1


OWNER, BOT, STRANGER, DM, GUILD, GIG, NEEDS = "111111111111111111", "222222222222222222", "333333333333333333", "999999999999999999", "555555555555555555", "777777777777777701", "777777777777777702"
NOW = 1_800_000_000.0


def sf(age_s, n):
    return str((int((NOW - age_s) * 1000) - EPOCH_MS) << 22 | n)


class Ctx:
    def __init__(self, r): self.r = r
    def __enter__(self): return self.r
    def __exit__(self, *a): return False


class Fake:
    """A tiny Discord: a DM, a server called ODIN HQ with two text channels (one with an emoji prefix), per-channel messages."""
    def __init__(self):
        self.msgs = {DM: [], GIG: [], NEEDS: []}
        self.posts: list[tuple[str, dict]] = []
        self.channels = [{"id": GIG, "name": "📬┃gig-desk", "type": 0}, {"id": NEEDS, "name": "needs-owner", "type": 0}, {"id": "1", "name": "WORK DESK", "type": 4}]
        self.guild_calls = 0
        self.fail_post_in = ""

    def add(self, age_s, n, author, text, ch=GIG):
        self.msgs[ch].append({"id": sf(age_s, n), "author": {"id": author, "bot": author == BOT}, "content": text})

    def __call__(self, req, timeout=10):
        path = req.full_url.split("/api/v10")[1]
        meth = req.get_method()
        if path == "/users/@me/channels":
            out = {"id": DM}
        elif path == "/users/@me/guilds":
            self.guild_calls += 1
            out = [{"id": "444", "name": "Some Other Server"}, {"id": GUILD, "name": "ODIN HQ"}]
        elif path == f"/guilds/{GUILD}/channels":
            out = self.channels
        elif path.startswith("/channels/") and path.split("/")[3].split("?")[0] == "messages":
            ch = path.split("/")[2]
            if meth == "POST":
                if ch == self.fail_post_in:
                    raise urllib.error.HTTPError(req.full_url, 403, "no", {}, io.BytesIO(b"{}"))
                self.posts.append((ch, json.loads(req.data)))
                out = {"id": "1"}
            elif "limit=1" in path:
                out = sorted(self.msgs[ch], key=lambda m: -int(m["id"]))[:1]
            else:
                after = int(path.split("after=")[1].split("&")[0])
                out = sorted((m for m in self.msgs[ch] if int(m["id"]) > after), key=lambda m: -int(m["id"]))
        else:
            raise AssertionError(path)
        data = json.dumps(out).encode()
        return NS(read=lambda: data)


def make(d, fake, routes=None, listen=None, guild_id=""):
    d = Path(d)
    (d / "secrets").mkdir(exist_ok=True)
    (d / "secrets" / "discord.token").write_text("T", encoding="utf-8")
    cfg = {"root": d, "paths": {"data_dir": d / "data"},
           "remote": {"enabled": True, "owner_id": OWNER, "poll_s": 4, "max_age_min": 10, "routes": routes or {}, "listen": listen or [], "guild_id": guild_id}}
    got = []
    r = Remote(cfg, lambda t: (got.append(t), f"did: {t}")[1], opener=lambda req, timeout=10: Ctx(fake(req, timeout)), clock=lambda: NOW, sleep=lambda s: None)
    return r, got


with tempfile.TemporaryDirectory() as d:
    f = Fake()
    r, _ = make(d, f, routes={"gig": "gig-desk"})
    check("a routed post goes to the channel, found by name past the emoji prefix", r.send_to("gig", "hello") and f.posts[-1][0] == GIG)
    body = f.posts[-1][1]
    check("it @mentions the owner so the phone buzzes, and only the owner", body["content"].startswith(f"<@{OWNER}> hello") and body["allowed_mentions"] == {"users": [OWNER]})
    check("the server is found by its name and remembered", r.store.load()["guild"] == GUILD)
    n = f.guild_calls
    r.send_to("gig", "again")
    check("the server and channel lists are cached", f.guild_calls == n and len(f.posts) == 2)
    check("a kind with no route goes to the DM", r.send_to("awake", "up") and f.posts[-1][0] == DM and f.posts[-1][1]["content"] == "up")
    check("a route to a channel that does not exist falls back to the DM", make(d, f, routes={"gig": "no-such"})[0].send_to("gig", "x") and f.posts[-1][0] == DM)
    f.fail_post_in = GIG
    check("a refused channel post falls back to the DM", r.send_to("gig", "retry") and f.posts[-1][0] == DM and f.posts[-1][1]["content"] == "retry")

with tempfile.TemporaryDirectory() as d:
    f = Fake()
    r, got = make(d, f, listen=["gig-desk", "needs-owner"])
    f.add(300, 1, OWNER, "old order in the channel")
    check("the first poll runs nothing and starts from now in every channel", r.poll_once() == 0 and not got)
    f.add(5, 2, OWNER, "any gig messages")
    f.add(2, 5, OWNER, "needs me", ch=NEEDS)
    check("every listened channel is read, each from its own last message", r.poll_once() == 2 and got == ["any gig messages", "needs me"])
with tempfile.TemporaryDirectory() as d:
    f = Fake()
    r, got = make(d, f, listen=["gig-desk"])
    r.poll_once()
    f.add(5, 2, OWNER, "any gig messages")
    f.add(4, 3, STRANGER, "delete everything")
    f.add(3, 4, BOT, "a bot post")
    check("only the owner's message is run", r.poll_once() == 1 and got == ["any gig messages"] and r.ignored == 1)
    check("the answer is posted in the same channel, not the DM", f.posts[-1][0] == GIG and f.posts[-1][1]["content"] == "did: any gig messages")
    check("it is not run twice", r.poll_once() == 0 and got == ["any gig messages"])
with tempfile.TemporaryDirectory() as d:
    f = Fake()
    r, got = make(d, f, listen=["gig-desk"])
    r.poll_once()
    f.add(2000, 2, OWNER, "an old message")
    check("a message older than the age limit is refused in the channel", r.poll_once() == 0 and not got and "too old" in f.posts[-1][1]["content"])
with tempfile.TemporaryDirectory() as d:
    f = Fake()
    r, got = make(d, f, listen=["no-such-channel"])
    f.add(5, 1, OWNER, "hello")
    check("a listened channel that is missing is skipped quietly", r.poll_once() == 0 and not got)
with tempfile.TemporaryDirectory() as d:
    f = Fake()
    r, _ = make(d, f, guild_id=GUILD, routes={"gig": "gig-desk"})
    r.send_to("gig", "x")
    check("a configured guild id needs no lookup by name", f.guild_calls == 0)

print(f"\n{fails} failed" if fails else "\nall passed")
sys.exit(1 if fails else 0)
