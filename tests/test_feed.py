"""Claude feed (inbox/update-*.md -> Discord) and the 'any updates' routing.   python tests/test_feed.py"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from odin.brain import Intent  # noqa: E402,F401
from odin.feed import Feed  # noqa: E402

fails = 0


def check(name, cond):
    global fails
    print(("PASS  " if cond else "FAIL  ") + name)
    fails += 0 if cond else 1


with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    inbox = d / "inbox"
    inbox.mkdir()
    t = {"now": 1000.0}
    fd = Feed(d, clock=lambda: t["now"])
    check("empty inbox -> nothing", fd.sync_inbox(inbox) == [])
    (inbox / "update-claude-1.md").write_text("# Discord is live\nOrders channel works.\n", encoding="utf-8")
    (inbox / "update-needs-2.md").write_text("Set up Gmail\nYou must enter the app password yourself.\n", encoding="utf-8")
    (inbox / "update-3.md").write_text("Plain name\n", encoding="utf-8")
    (inbox / "notes.md").write_text("not an update", encoding="utf-8")
    (inbox / "update-bad name.md").write_text("ignored", encoding="utf-8")
    got = fd.sync_inbox(inbox)
    check("three updates read", len(got) == 3)
    check("kinds", sorted(r["kind"] for r in got) == ["claude", "claude", "needs"])
    check("title strips markdown", any(r["title"] == "Discord is live" for r in got))
    check("body kept", any(r["body"] == "Orders channel works." for r in got))
    check("files moved to processed", [p.name for p in inbox.glob("update-*.md")] == ["update-bad name.md"] and len(list((inbox / "processed").glob("*"))) == 3)
    check("unrelated files untouched", (inbox / "notes.md").exists() and (inbox / "update-bad name.md").exists())
    check("not posted twice", fd.sync_inbox(inbox) == [])
    check("recent newest first, limited", len(fd.recent(2)) == 2)
    t["now"] = 1000.0 + 40 * 3600
    check("max_age filter", fd.recent(5, max_age_h=36) == [])
    (inbox / "update-claude-9.md").write_text("Token\nmy password is hunter2\n", encoding="utf-8")
    r = fd.sync_inbox(inbox)[0]
    check("secret-looking update withheld", "hunter2" not in r["title"] + r["body"] and "withheld" in r["title"])
    check("discord text has head", fd.discord_text({"kind": "needs", "title": "x", "body": "y"}).startswith("**NEEDS YOU: x**"))
    for i in range(40):
        (inbox / f"update-claude-x{i}.md").write_text(f"n{i}\n", encoding="utf-8")
    fd.sync_inbox(inbox)
    check("feed capped", len(fd.store.load()["items"]) == 30)

from odin.brain import route_rules  # noqa: E402

for phrase, want in [("Nice, but any updates?", "briefing"), ("any updates", "briefing"), ("what's new", "briefing"),
                     ("update", "briefing"), ("claude updates", "claude_updates"), ("what has claude done", "claude_updates"),
                     ("any gig messages", "gigs"), ("check gigs", "gigs"),
                     ("i have connected check and let me know is it wokring", "health"), ("is gmail connected", "health"),
                     ("is it working?", "health"), ("check if discord is working", "health"), ("are you working", "health"),
                     ("health check", "health"), ("yea working on it", "chat"), ("good", "chat"), ("nice", "chat"), ("okay", "end_chat"), ("thanks", "end_chat")]:
    got = route_rules(phrase)
    check(f"route {phrase!r}", got is not None and got.action == want)

print(f"\n{fails} failure(s)")
sys.exit(1 if fails else 0)
