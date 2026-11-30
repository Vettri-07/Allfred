"""Control ODIN from the phone through a private Discord DM. OFF until config.toml has [remote] enabled = true.

How it works: ODIN opens a direct message channel between his own bot and the owner, and checks it every few seconds
(plain HTTPS, outbound only: nothing listens on this PC and no router port is opened).

Who may command him: only the Discord account whose id is in [remote] owner_id. A message from anyone else is ignored.
Messages older than max_age_min are not run (the laptop may have been asleep); ODIN says so instead.

What the phone may not do, whatever the message says:
  - money: pay, purchase, transfer, trade (tier ask_twice) and anything tier never: refused, "do it at the laptop"
  - secrets: a message that looks like a password, card number, CVV, OTP or seed phrase is refused, and the owner is told to delete it
  - quit: ODIN cannot be restarted from the phone, so he will not quit from it
Changes (tier ask_once) are confirmed on the phone with a yes, exactly as by voice.

The bot token lives in secrets/discord.token (made by tools/discord_setup.py), never in config.toml and never in a log.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

from .store import JsonStore
from .tiers import ASK_TWICE, NEVER, tier_of

log = logging.getLogger("odin.remote")

API = "https://discord.com/api/v10"
UA = "DiscordBot (https://localhost/odin, 1.0)"
EPOCH_MS = 1420070400000                         # Discord snowflake epoch
ID_RE = re.compile(r"^\d{15,25}$")
PHONE_DENIED = {"quit"}                          # actions that make no sense, or cannot be undone, from the phone
DEFAULT_ROUTES: dict[str, str] = {}              # kind -> ODIN HQ channel name. Empty = everything goes to the DM. config.toml [remote.routes] sets them
ROUTE_TTL_S = 600.0                              # how long the server's channel list is trusted

SECRET_RE = re.compile(
    r"(\bpass(word|code|wd)\b|\bcvv\b|\bcvc\b|\botp\b|\bone[- ]time (code|password)\b|\bseed phrase\b|\bprivate key\b|\bsecret key\b|\bapi key\b"
    r"|\bcard (number|no)\b|\baccount number\b|\bsocial security\b|\baadhaar\b|\bpan (card|number)\b|\b(?:\d[ -]?){13,19}\b)", re.I)

MONEY_RE = re.compile(
    r"(^|\b(?:please|can you|could you|go and|and|then|odin)\s+)"
    r"(pay|purchase|buy|order|checkout|check out|transfer|wire|donate|invest|trade|swap|send (?:him |her |them )?(?:money|funds|rs\.?|inr|usd|\$|₹)|make (?:a|the) (?:payment|purchase|transfer|order)|place (?:an|the|my) order|complete (?:the|my) (?:payment|purchase|order))\b",
    re.I)


def snowflake_time(sid: str) -> float:
    """When a Discord message id was created, as epoch seconds."""
    return ((int(sid) >> 22) + EPOCH_MS) / 1000.0


MENTION_RE = re.compile(r"<(?:[@#][!&]?|a?:\w+:)\d+>")     # Discord's <#channel>, <@user>, <@&role> and emoji ids: long numbers, not secrets


def strip_mentions(text: str) -> str:
    return " ".join(MENTION_RE.sub(" ", text).split())


def refusal_for(text: str) -> str | None:
    """Words that must never be acted on from the phone. None = fine so far (the routed action is checked too)."""
    text = strip_mentions(text)
    if SECRET_RE.search(text):
        return "That looks like a password, a card or a code. Do not send those here, boss. Delete the message, and keep such things for the laptop."
    if MONEY_RE.search(text.strip()):
        return "Payments are never made from the phone, boss. Do that at the laptop, and I will ask you twice."
    return None


def run_phone_command(text: str, actions, brain, ui_sink: Callable[[tuple], None] | None = None) -> str:
    """One command from the phone -> the reply to send back. Same router and actions as by voice, with the phone's limits."""
    text = strip_mentions(text)
    if not text:
        return "Text only, boss."
    bad = refusal_for(text)
    if bad:
        return bad
    ap = actions.approvals
    tier = ap.pending_tier()
    if tier in (ASK_TWICE, NEVER):
        ap.cancel()                                      # a money question is open at the laptop: the phone cannot answer it
        return "That one touches your money or your secrets. Answer it at the laptop, boss. I have dropped it for now."
    res = actions.try_approval(text)
    if res is None:
        res = actions.try_pending(text)
    if res is None:
        intent = brain.decide(text)
        t = tier_of(intent.action, actions.cfg.get("tiers"))
        if t in (ASK_TWICE, NEVER):
            return "Money and secrets are never handled from the phone, boss. Do that at the laptop, and I will ask you twice."
        if intent.action in PHONE_DENIED:
            return "I will not quit from the phone, boss. I could not be woken again. Do it at the laptop."
        res = actions.execute(intent)
    if ui_sink:
        for cmd in res.ui:
            if cmd and cmd[0] != "quit":
                ui_sink(cmd)
    return res.text or "Done."


def run_relay(text: str, tasks) -> str:
    """A message typed in a relay channel (#claude-tasks): it is for Claude, not for ODIN's own brain. Queue it and say so."""
    text = strip_mentions(text)
    if not text:
        return "Text only, boss."
    if SECRET_RE.search(text):
        return "That looks like a password, a card or a code. Do not send those here, boss. Delete the message. I did not pass it on."
    rec = tasks.add(text if len(text) <= 200 else text[:197] + "...", text[200:800] if len(text) > 200 else "")
    return f"Passed to Claude, boss. Number {rec['id']}. Claude answers here when next at work."


class Remote:
    """The Discord DM listener. poll_once() does one round and is what the tests drive; run() loops it in a thread."""

    def __init__(self, cfg: dict, handler: Callable[[str], str], opener: Callable | None = None,
                 clock: Callable[[], float] = time.time, sleep: Callable[[float], None] = time.sleep):
        r = cfg.get("remote", {})
        self.enabled_cfg = bool(r.get("enabled", False))
        self.owner = str(r.get("owner_id", "")).strip()
        self.poll_s = max(2.0, float(r.get("poll_s", 4)))
        self.max_age_s = max(60.0, float(r.get("max_age_min", 10)) * 60)
        root = Path(cfg["root"])
        tf = Path(r.get("token_file") or "secrets/discord.token")
        self.token_file = tf if tf.is_absolute() else root / tf
        self.handler = handler
        self.opener = opener or urllib.request.urlopen
        self.clock = clock
        self.sleep = sleep
        self.guild_cfg = str(r.get("guild_id", "")).strip()
        self.routes = {**DEFAULT_ROUTES, **{str(k): str(v) for k, v in (r.get("routes") or {}).items()}}
        self.listen = [str(x) for x in (r.get("listen") or [])]
        self.relay = {self._norm(str(x)) for x in (r.get("relay") or [])}      # listened channels whose messages go to Claude's queue, not ODIN's brain
        self.relay_handler: Callable[[str], str] | None = None
        self._chan_cache: tuple[float, dict[str, str]] = (0.0, {})
        self.store = JsonStore(Path(cfg["paths"]["data_dir"]) / "remote.json", {"dm": "", "last": "", "guild": "", "ch": {}})
        self._token = ""
        self._stop = threading.Event()
        self._fails = 0
        self.dead = ""                                   # why it gave up for good (bad token), shown in the log only
        self.ignored = 0                                 # messages from anyone but the owner
        self._lock = threading.Lock()

    # ------------------------------------------------------------ state
    def token(self) -> str:
        if not self._token:
            try:
                self._token = self.token_file.read_text(encoding="utf-8").strip()
            except OSError:
                self._token = ""
        return self._token

    @property
    def enabled(self) -> bool:
        return self.enabled_cfg and bool(ID_RE.match(self.owner)) and bool(self.token()) and not self.dead

    # ------------------------------------------------------------ Discord REST
    def _call(self, method: str, path: str, body: dict | None = None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(API + path, data=data, method=method, headers={
            "Authorization": "Bot " + self.token(), "User-Agent": UA, "Content-Type": "application/json"})
        try:
            with self.opener(req, timeout=10) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as e:
            if e.code in (401, 403) and path in ("/users/@me", "/users/@me/channels"):
                self.dead = "Discord refused the bot token"
            if e.code == 429:
                try:
                    wait = float(json.loads(e.read().decode("utf-8")).get("retry_after", 5))
                except Exception:  # noqa: BLE001
                    wait = 5.0
                raise RateLimited(wait) from None
            raise
        return json.loads(raw.decode("utf-8")) if raw else None

    def dm_channel(self) -> str:
        st = self.store.load()
        if st["dm"]:
            return st["dm"]
        ch = self._call("POST", "/users/@me/channels", {"recipient_id": self.owner})
        st["dm"] = str(ch["id"])
        self.store.save(st)
        return st["dm"]

    def send(self, text: str) -> bool:
        """Message the owner's DM. Never raises."""
        if not self.enabled:
            return False
        try:
            self._call("POST", f"/channels/{self.dm_channel()}/messages", {"content": text[:1900]})
            return True
        except Exception as e:  # noqa: BLE001
            log.warning("discord send failed: %s", type(e).__name__)
            return False

    # ------------------------------------------------------------ the ODIN HQ server's channels
    @staticmethod
    def _norm(name: str) -> str:
        return re.sub(r"[^a-z0-9]", "", name.lower())          # "gig-desk" and "📬┃gig-desk" are the same channel

    def guild(self) -> str:
        """The ODIN HQ server id: from config, else found by name (a server the bot is in with "odin" in its name)."""
        if self.guild_cfg:
            return self.guild_cfg
        st = self.store.load()
        if st["guild"]:
            return st["guild"]
        for g in self._call("GET", "/users/@me/guilds") or []:
            if "odin" in (g.get("name") or "").lower():
                with self.store.lock:                     # read-modify-write under the lock: the poll thread keeps "last" in the same file
                    st = self.store.load()
                    st["guild"] = str(g["id"])
                    self.store.save(st)
                return st["guild"]
        return ""

    def channel_id(self, name: str) -> str | None:
        """A text channel of the server by name (exact first, then contained), or None. The list is cached for ten minutes."""
        want = self._norm(name)
        if not want:
            return None
        ts, chans = self._chan_cache
        if not chans or self.clock() - ts > ROUTE_TTL_S:
            gid = self.guild()
            if not gid:
                return None
            chans = {self._norm(c["name"]): str(c["id"]) for c in (self._call("GET", f"/guilds/{gid}/channels") or []) if c.get("type") in (0, 5)}
            self._chan_cache = (self.clock(), chans)
        if want in chans:
            return chans[want]
        return next((cid for n, cid in chans.items() if want in n), None)

    def send_to(self, kind: str, text: str) -> bool:
        """Post to the channel routed for this kind of message (with an @mention of the owner, so the phone buzzes even if the server is
        muted); no route, no such channel, or any failure -> his DM instead. Never raises."""
        if not self.enabled:
            return False
        name = self.routes.get(kind)
        if name:
            try:
                cid = self.channel_id(name)
                if cid:
                    body = {"content": f"<@{self.owner}> {text}"[:1900], "allowed_mentions": {"users": [self.owner]}}
                    self._call("POST", f"/channels/{cid}/messages", body)
                    return True
            except Exception as e:  # noqa: BLE001
                log.warning("discord channel post failed (%s); using the DM", type(e).__name__)
        return self.send(text)

    # ------------------------------------------------------------ one round
    def _post(self, ch: str, text: str) -> None:
        """Answer in the channel the order came from. Never raises."""
        try:
            self._call("POST", f"/channels/{ch}/messages", {"content": text[:1900]})
        except Exception as e:  # noqa: BLE001
            log.warning("discord reply failed: %s", type(e).__name__)

    def poll_once(self) -> int:
        """Fetch new orders (the DM, and any channel in [remote] listen) and answer them. -> how many commands were run."""
        if not self.enabled:
            return 0
        ran = self._poll_channel(self.dm_channel(), "dm")
        for name in self.listen:
            try:
                cid = self.channel_id(name)
            except RateLimited:
                raise
            except Exception as e:  # noqa: BLE001
                log.warning("remote: cannot look up channel %s (%s)", name, type(e).__name__)
                continue
            if cid:
                ran += self._poll_channel(cid, cid, relay=self._norm(name) in self.relay)
        return ran

    def _poll_channel(self, ch: str, slot: str, relay: bool = False) -> int:
        """One channel. slot is "dm" for the direct message, else the channel id (where its last-seen message is kept)."""
        st = self.store.load()
        last = st["last"] if slot == "dm" else st["ch"].get(slot, "")
        if not last:                                      # first run: start from now, never replay old messages
            latest = self._call("GET", f"/channels/{ch}/messages?limit=1") or []
            last = str(latest[0]["id"]) if latest else "0"
            if slot == "dm":
                st["last"] = last
            else:
                st["ch"][slot] = last
            self.store.save(st)
            log.info("remote: listening from now on (%s)", "DM" if slot == "dm" else "channel")
            return 0
        msgs = self._call("GET", f"/channels/{ch}/messages?after={last}&limit=50") or []
        msgs.sort(key=lambda m: int(m["id"]))
        ran = 0
        for m in msgs:
            if slot == "dm":
                st["last"] = str(m["id"])
            else:
                st["ch"][slot] = str(m["id"])
            self.store.save(st)                           # remembered before running, so a crash never repeats a command
            author = m.get("author") or {}
            if author.get("bot"):
                continue
            if str(author.get("id")) != self.owner:
                self.ignored += 1
                log.warning("remote: ignored a message from someone who is not the owner")
                continue
            text = (m.get("content") or "").strip()
            if not text:
                self._reply(ch, slot, "Text only, boss.")
                continue
            if self.clock() - snowflake_time(m["id"]) > self.max_age_s:
                self._reply(ch, slot, "That message is too old to trust, boss. Send it again if you still want it.")
                continue
            log.info("remote command: %r", text[:80])
            try:
                with self._lock:
                    reply = (self.relay_handler if relay and self.relay_handler else self.handler)(text)
            except Exception:  # noqa: BLE001
                log.exception("remote command failed")
                reply = "Something broke on my side, boss. Check the log."
            self._reply(ch, slot, reply)
            ran += 1
        return ran

    def _reply(self, ch: str, slot: str, text: str) -> None:
        if slot == "dm":
            self.send(text)                               # the DM keeps its own path (and its test hooks)
        else:
            self._post(ch, text)

    # ------------------------------------------------------------ loop
    def run(self) -> None:
        if not self.enabled:
            log.info("remote is off or not configured")
            return
        log.info("remote: Discord DM channel is on")
        while not self._stop.is_set():
            wait = self.poll_s
            try:
                self.poll_once()
                self._fails = 0
            except RateLimited as e:
                wait = e.wait + 1
            except Exception as e:  # noqa: BLE001
                self._fails += 1
                wait = min(120.0, self.poll_s * (2 ** min(self._fails, 5)))
                if self._fails in (1, 5, 20):
                    log.warning("remote poll failed (%s), retry in %.0fs", type(e).__name__, wait)
            if self.dead:
                log.error("remote stopped: %s. Run tools/discord_setup.py again.", self.dead)
                return
            self._stop.wait(wait)

    def start(self) -> threading.Thread | None:
        if not self.enabled:
            return None
        t = threading.Thread(target=self.run, name="remote", daemon=True)
        t.start()
        return t

    def stop(self) -> None:
        self._stop.set()


class RateLimited(Exception):
    def __init__(self, wait: float):
        super().__init__(f"rate limited for {wait}s")
        self.wait = wait
