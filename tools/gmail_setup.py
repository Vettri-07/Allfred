"""Connect ODIN's gig desk to Gmail (read-only). Run it yourself:   .venv\\Scripts\\python.exe tools\\gmail_setup.py

ODIN needs a Gmail APP PASSWORD, not your real Gmail password. It lets him read mail and nothing else, and you can delete it
at any time in your Google account. ODIN can never send mail: the code that reads is read-only and there is no sending code.

  1. Turn on 2-Step Verification:  https://myaccount.google.com/security   (skip if it is already on)
  2. Make an app password:         https://myaccount.google.com/apppasswords   (name it ODIN)
  3. Copy the 16 letters Google shows, then run this script and paste them when asked.

The password is typed hidden (nothing shows as you paste: that is normal). If your window will not take a paste, run it with --show.
It is saved only in secrets\\gmail.token, which is kept out of GitHub, and never in config.toml or a log.
"""
from __future__ import annotations

import getpass
import imaplib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config.toml"
TOKEN = ROOT / "secrets" / "gmail.token"


def current_email() -> str:
    try:
        m = re.search(r'(?ms)^\[gigs\]\s*\n(.*?)(?=^\[|\Z)', CONFIG.read_text(encoding="utf-8"))
        e = re.search(r'^\s*email\s*=\s*"([^"]*)"', m.group(1), re.M) if m else None
        return e.group(1) if e else ""
    except OSError:
        return ""


def test_login(user: str, password: str) -> str:
    """'' = it works, otherwise the reason in plain words."""
    try:
        m = imaplib.IMAP4_SSL("imap.gmail.com", 993, timeout=25)
    except OSError as e:
        return f"I could not reach Gmail ({type(e).__name__}). Check the internet and try again."
    try:
        m.login(user, password)
        m.select("INBOX", readonly=True)
        m.logout()
        return ""
    except imaplib.IMAP4.error as e:
        msg = (e.args[0].decode("utf-8", "replace") if e.args and isinstance(e.args[0], bytes) else str(e)).strip()
        if "application-specific" in msg.lower() or "app password" in msg.lower():
            return "Gmail wants an APP PASSWORD (step 2 above), not your normal password."
        if "imap" in msg.lower() and "disabled" in msg.lower():
            return "IMAP is switched off in Gmail. Gmail > Settings > See all settings > Forwarding and POP/IMAP > Enable IMAP."
        return "Gmail refused that name or password. Check the address and the 16 letters, then try again."
    except OSError as e:
        return f"The connection broke ({type(e).__name__}). Try again."


def write_config(user: str) -> None:
    text = CONFIG.read_text(encoding="utf-8") if CONFIG.exists() else ""
    if not re.search(r"(?m)^\[gigs\]\s*$", text):
        text = text.rstrip() + f'\n\n[gigs]\nenabled = true\nemail = "{user}"\n'
    else:
        def fix(m: re.Match) -> str:
            body = m.group(2)
            for key, val in (("enabled", "true"), ("email", f'"{user}"')):
                if re.search(rf"(?m)^\s*{key}\s*=", body):
                    body = re.sub(rf"(?m)^(\s*{key}\s*=).*$", lambda x: f"{x.group(1)} {val}", body)
                else:
                    body = f"{key} = {val}\n" + body
            return m.group(1) + body
        text = re.sub(r"(?ms)(^\[gigs\]\s*\n)(.*?)(?=^\[|\Z)", fix, text, count=1)
    CONFIG.write_text(text, encoding="utf-8")


def main() -> int:
    show = "--show" in sys.argv
    print(__doc__.split("It is saved")[0].strip(), "\n")
    default = current_email()
    user = input(f"Your Gmail address{f' [{default}]' if default else ''}: ").strip() or default
    if not re.fullmatch(r"[\w.+-]+@gmail\.com|[\w.+-]+@googlemail\.com", user, re.I):
        print("That does not look like a Gmail address. Nothing was saved.")
        return 1
    password = (input if show else getpass.getpass)("The 16-letter app password (you may paste it, with or without spaces): ")
    password = re.sub(r"\s+", "", password)
    if len(password) != 16 or not password.isalpha():
        print("An app password is exactly 16 letters. Nothing was saved. (A normal Gmail password will not work.)")
        return 1
    print("Testing the login (read-only)...")
    why = test_login(user, password)
    if why:
        print("It did not work:", why, "\nNothing was saved.")
        return 1
    TOKEN.parent.mkdir(exist_ok=True)
    TOKEN.write_text(password, encoding="utf-8")
    write_config(user)
    print("Saved. ODIN can now read your Fiverr and Upwork mail, and only read it.")
    print("Restart ODIN (the icon on your desktop turns him off and on) and he starts watching.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
