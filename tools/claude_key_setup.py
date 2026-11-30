"""Give ODIN a Claude brain. Run it yourself:   .venv\\Scripts\\python.exe tools\\claude_key_setup.py

  1. Make an API key at https://console.anthropic.com  (Settings > API keys > Create key, name it ODIN).
     Also set a small monthly spend limit there (Settings > Limits) BEFORE you use it. API use is billed separately from a Claude plan.
  2. Run this script and paste the key when asked (typed hidden; use --show if your window will not take a paste).

It makes ONE tiny test call (a few tokens, a fraction of a cent) to check the key, saves the key only in secrets\\anthropic.key
(kept out of GitHub, never in config.toml or a log), and asks before it switches ODIN's brain to Claude.
To go back to the local brain at any time: set  backend = "ollama"  under [brain] in config.toml and restart ODIN.
"""
from __future__ import annotations

import getpass
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config.toml"
KEYFILE = ROOT / "secrets" / "anthropic.key"
MODEL = "claude-haiku-5-5"


def test_key(key: str) -> str:
    """'' = the key works, otherwise the reason in plain words."""
    body = {"model": MODEL, "max_tokens": 5, "messages": [{"role": "user", "content": "Reply with the word OK."}]}
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=json.dumps(body).encode(), method="POST",
                                 headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            json.load(r)
        return ""
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode("utf-8", "replace")).get("error", {}).get("message", "")
        except Exception:  # noqa: BLE001
            msg = ""
        if e.code in (401, 403):
            return "Anthropic refused that key. Check you copied all of it."
        if "credit balance" in msg.lower() or e.code == 402:
            return "The key is real but the account has no credit yet. Add credit yourself in the Console (ODIN never pays), then run this again."
        return f"Anthropic answered with an error (HTTP {e.code}). {msg[:120]}"
    except OSError as e:
        return f"I could not reach Anthropic ({type(e).__name__}). Check the internet and try again."


def set_backend(value: str) -> None:
    text = CONFIG.read_text(encoding="utf-8")
    m = re.search(r"(?ms)(^\[brain\]\s*\n)(.*?)(?=^\[|\Z)", text)
    if not m:
        raise SystemExit("No [brain] section in config.toml.")
    body = m.group(2)
    if re.search(r"(?m)^\s*backend\s*=", body):
        body = re.sub(r'(?m)^(\s*backend\s*=)\s*"[^"]*"', lambda x: f'{x.group(1)} "{value}"', body)
    else:
        body = f'backend = "{value}"\n' + body
    CONFIG.write_text(text[:m.start(2)] + body + text[m.end(2):], encoding="utf-8")


def main() -> int:
    show = "--show" in sys.argv
    print(__doc__.split("It makes ONE")[0].strip(), "\n")
    key = (input if show else getpass.getpass)("Paste the API key (starts with sk-ant-): ").strip()
    if not re.fullmatch(r"sk-ant-[\w\-]{20,}", key):
        print("That does not look like an Anthropic API key. Nothing was saved.")
        return 1
    print("Testing the key with one tiny call...")
    why = test_key(key)
    if why:
        print("It did not work:", why, "\nNothing was saved.")
        return 1
    KEYFILE.parent.mkdir(exist_ok=True)
    KEYFILE.write_text(key, encoding="utf-8")
    print("The key works and is saved.")
    ans = input("Switch ODIN's brain to Claude now? He will then think with Claude (small cost per message). [y/N]: ").strip().lower()
    if ans in ("y", "yes"):
        set_backend("claude")
        print('Done: backend = "claude". Restart ODIN (the desktop icon) and he thinks with Claude.')
    else:
        print('Left as it was. To switch later, set backend = "claude" under [brain] in config.toml and restart ODIN.')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
