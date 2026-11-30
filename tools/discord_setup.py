"""Connect ODIN to a Discord bot of your own, so you can command him from your phone.   python tools\\discord_setup.py

You type the bot token and your Discord user id here, in this window. Nothing is sent anywhere except to Discord.
The token is saved to secrets\\discord.token (not in config.toml, not in any log). Run with --help-steps to see the Discord side.
"""
import getpass
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API = "https://discord.com/api/v10"
UA = "DiscordBot (https://localhost/odin, 1.0)"

STEPS = r"""
On the Discord side (once, about 5 minutes, free):
 1. Go to https://discord.com/developers/applications and press New Application. Name it ODIN.
 2. Open the Bot tab. Turn Public Bot OFF and Message Content Intent ON, then Save. (If Save complains about an install
    link, open Installation and set Install Link to None first.) Then press Reset Token and copy it (Discord shows it once).
 3. In Discord, make a private server with only you in it (the + button on the left, Create My Own, For me and my friends).
 4. Back in the developer page: OAuth2 > URL Generator. Tick "bot", then tick exactly three permissions: View Channels,
    Send Messages and Read Message History. Open the link it makes, pick your private server and press Authorize.
 5. Right-click the private server's icon > Privacy Settings > turn ON "Direct Messages" (so the bot may message you).
 6. Run this tool again without --help-steps and paste the token when asked. At the user id prompt either paste your own
    Discord user id (Settings > Advanced > Developer Mode ON, right-click your name, Copy User ID) or just press Enter:
    the tool then finds you as the owner of the server whose name contains "odin".
"""


def call(token: str, method: str, path: str, body: dict | None = None):
    req = urllib.request.Request(API + path, data=json.dumps(body).encode() if body is not None else None, method=method,
                                 headers={"Authorization": "Bot " + token, "User-Agent": UA, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        raw = r.read()
    return json.loads(raw) if raw else None


def main() -> int:
    if "--help-steps" in sys.argv:
        print(STEPS)
        return 0
    print("ODIN and Discord. Press Ctrl+C to stop at any time. See the steps with:  python tools\\discord_setup.py --help-steps\n")
    if "--show" in sys.argv:
        token = input("Paste the bot token (VISIBLE on screen, clear the window after): ").strip()
    else:
        token = getpass.getpass("Paste the bot token (it will not show as you type; use Ctrl+V or Shift+Insert, then Enter): ").strip()
    owner = input("Your Discord user id (numbers only), or just press Enter to let ODIN find it from the ODIN HQ server you own: ").strip()
    if not token:
        print("The token must not be empty.")
        return 1
    if owner and not (owner.isdigit() and 15 <= len(owner) <= 25):
        print("That does not look right: the user id must be 17 to 19 digits (or leave it empty).")
        return 1
    if False:
        print("That does not look right: the token must not be empty and the user id must be 17 to 19 digits.")
        return 1
    try:
        me = call(token, "GET", "/users/@me")
    except urllib.error.HTTPError as e:
        print(f"Discord refused the token (HTTP {e.code}). Reset the token in the developer page and try again.")
        return 1
    except OSError as e:
        print(f"Could not reach Discord: {type(e).__name__}. Check the internet and try again.")
        return 1
    print(f"The bot is called: {me.get('username')}")
    if not owner:
        try:
            owner = ""
            for g in call(token, "GET", "/users/@me/guilds") or []:
                if "odin" in (g.get("name") or "").lower():
                    owner = str(call(token, "GET", f"/guilds/{g['id']}").get("owner_id") or "")
                    print(f"Found the server: {g.get('name')}")
                    break
        except urllib.error.HTTPError as e:
            print(f"Could not look up the server (HTTP {e.code}).")
            return 1
        except Exception as e:
            print(f"Could not look up the server: {type(e).__name__}: {e}")
            return 1
        if not owner:
            print("ODIN is not in a server called ODIN HQ yet. Press Authorize on the invite first, then run this again.")
            return 1
    try:
        ch = call(token, "POST", "/users/@me/channels", {"recipient_id": owner})
        call(token, "POST", f"/channels/{ch['id']}/messages",
             {"content": "the owner, ODIN is here. Once ODIN is restarted with the settings below, send me an order in this chat."})
    except urllib.error.HTTPError as e:
        why = {403: "the bot and you share no server, or DMs from that server are off (step 4 and step 6)",
               400: "that user id is not valid"}.get(e.code, f"HTTP {e.code}")
        try:
            detail = e.read().decode("utf-8", "replace")[:300]
        except Exception:
            detail = ""
        print(f"Could not open a private chat with you: {why}. {detail}")
        return 1
    except Exception as e:
        print(f"Could not send the hello: {type(e).__name__}: {e}")
        return 1
    secrets = ROOT / "secrets"
    secrets.mkdir(exist_ok=True)
    (secrets / "discord.token").write_text(token, encoding="utf-8")
    print(f"""
Saved the token to {secrets / 'discord.token'}. A hello was sent to your Discord DM.
Now add this to E:\\ODIN\\config.toml, then restart ODIN:

[remote]
enabled = true
owner_id = "{owner}"

Then, in the DM, send:  what time is it
Payments, passwords and card details are always refused from the phone. Orders older than 10 minutes are not run.""")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nStopped.")
        sys.exit(1)
