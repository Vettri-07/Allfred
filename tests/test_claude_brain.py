"""Claude as ODIN's brain (no network: urlopen is faked).   python tests/test_claude_brain.py"""
import io
import json
import sys
import tempfile
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import odin.brain as B  # noqa: E402

fails = 0


def check(name, cond):
    global fails
    print(("PASS  " if cond else "FAIL  ") + name)
    fails += 0 if cond else 1


class Resp:
    def __init__(self, obj):
        self.b = json.dumps(obj).encode()

    def read(self):
        return self.b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def decision(action="chat", say="So it is."):
    return {"content": [{"type": "tool_use", "name": "decide", "input": {"action": action, "say": say}}], "usage": {"input_tokens": 400, "output_tokens": 20}}


def text_reply(t):
    return {"content": [{"type": "text", "text": t}], "usage": {"input_tokens": 50, "output_tokens": 10}}


seen = []
mode = {"v": "ok"}
real = B.urllib.request.urlopen


def fake(req, timeout=0):
    url = req.full_url
    if "anthropic.com" not in url:
        raise urllib.error.URLError("no local model in tests")
    seen.append((req.get_header("X-api-key"), json.loads(req.data)))
    if mode["v"] == "401":
        raise urllib.error.HTTPError(url, 401, "x", {}, io.BytesIO(b'{"error":{"message":"invalid x-api-key"}}'))
    if mode["v"] == "credit":
        raise urllib.error.HTTPError(url, 400, "x", {}, io.BytesIO(b'{"error":{"message":"Your credit balance is too low"}}'))
    if mode["v"] == "down":
        raise urllib.error.URLError("offline")
    body = json.loads(req.data)
    return Resp(decision("chat", "Ravens fly home.") if body.get("tools") else text_reply("Ravens carry memory."))


B.urllib.request.urlopen = fake
try:
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "secrets").mkdir()
        cfg = {"root": d, "user_name": "boss", "paths": {"data_dir": d / "data"},
               "brain": {"backend": "claude", "url": "http://127.0.0.1:1", "model": "local", "keep_alive": "1m", "timeout_s": 5,
                         "history_turns": 6, "claude_daily_cap": 3}}
        b = B.Brain(cfg)
        check("no key -> Claude off", not b.claude_on())
        check("no key status says local", "local model" in b.status())
        (d / "secrets" / "anthropic.key").write_text("sk-ant-test-0000000000000000000000", encoding="utf-8")
        b = B.Brain(cfg)
        check("key present -> Claude on", b.claude_on())
        it = b.decide("tell me a riddle about ravens")
        check("decision comes from Claude", it.action == "chat" and it.say == "Ravens fly home.")
        check("key sent in header only", seen[-1][0] == "sk-ant-test-0000000000000000000000" and "sk-ant" not in json.dumps(seen[-1][1]))
        check("forced tool decide with schema", seen[-1][1]["tool_choice"]["name"] == "decide" and seen[-1][1]["tools"][0]["input_schema"]["required"] == ["action", "say"])
        check("model is haiku by default", seen[-1][1]["model"] == "claude-haiku-5-5")
        check("plain text path", b._plain("sys", "q", 100) == "Ravens carry memory.")
        check("usage logged", len((d / "data" / "claude_usage.csv").read_text().splitlines()) == 2 and "sk-ant" not in (d / "data" / "claude_usage.csv").read_text())
        check("status counts calls", "2 of 3" in b.status())
        b._plain("sys", "q", 100)
        check("daily cap reached -> falls back", not b.claude_on() and "limit" in b.status())
        n = len(seen)
        b.decide("tell me a riddle about ravens")
        check("past the cap no Claude call is made", len(seen) == n)
        b2 = B.Brain(cfg)
        mode["v"] = "401"
        b2.decide("tell me a riddle about ravens")
        check("refused key switches Claude off for the run", b2._cl_dead and not b2.claude_on() and "refused" in b2.status())
        mode["v"] = "credit"
        b3 = B.Brain(cfg)
        b3.decide("tell me a riddle about ravens")
        check("empty balance switches Claude off", "no credit" in b3._cl_dead)
        mode["v"] = "down"
        b4 = B.Brain(cfg)
        it = b4.decide("tell me a riddle about ravens")
        check("outage falls back to the local brain (no crash)", it.action == "chat" and it.source == "llm-error")
        cfg["brain"]["fallback_local"] = False
        b5 = B.Brain(cfg)
        it = b5.decide("tell me a riddle about ravens")
        check("fallback off -> polite failure line", "greater mind" in it.say)
        cfg["brain"]["backend"] = "ollama"
        b6 = B.Brain(cfg)
        check("backend ollama -> Claude never used", not b6.claude_on() and "local model" in b6.status())
        ok, info = b6.ping()
        check("ping on local backend does not claim Claude", "claude" not in info.lower())
        mode["v"] = "ok"
        cfg["brain"]["backend"] = "claude"
        b7 = B.Brain(cfg)
        check("ping on Claude backend", b7.ping() == (True, "claude claude-haiku-5-5"))
        n = len(seen)
        b7.warm()
        check("warm does nothing while Claude is the brain", len(seen) == n)
finally:
    B.urllib.request.urlopen = real

print(f"\n{fails} failure(s)")
sys.exit(1 if fails else 0)
