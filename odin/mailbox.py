"""A read-only window onto the owner's Gmail, so the gig desk can see Fiverr and Upwork notification emails.

Plain IMAP over SSL with a Gmail app password (made by tools/gmail_setup.py, kept in secrets/gmail.token, never in a log).
ODIN only READS: the folder is opened read-only and messages are fetched with BODY.PEEK, so nothing is marked read, moved,
deleted or sent. He cannot send mail: there is no code here that does.
"""
from __future__ import annotations

import email
import html
import imaplib
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from email import policy
from email.header import decode_header, make_header
from email.utils import parseaddr, parsedate_to_datetime
from typing import Callable

log = logging.getLogger("odin.mailbox")

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MAX_PER_POLL = 30


class MailError(Exception):
    """kind is 'login' (Gmail refused the name or app password) or 'net' (anything else: offline, timeout)."""

    def __init__(self, kind: str, msg: str = ""):
        super().__init__(msg or kind)
        self.kind = kind


@dataclass
class Mail:
    uid: int
    sender_name: str
    sender_addr: str
    subject: str
    when: float          # epoch seconds
    body: str            # plain text, links left in
    auth: str            # the Authentication-Results header, lower case (SPF / DKIM / DMARC verdicts)


def _imap_date(dt: datetime) -> str:
    return f"{dt.day:02d}-{MONTHS[dt.month - 1]}-{dt.year}"          # never strftime: %b follows the PC's language


def _decode(h) -> str:
    try:
        return str(make_header(decode_header(str(h or ""))))
    except Exception:  # noqa: BLE001
        return str(h or "")


def _text_of(msg) -> str:
    plain = html_part = ""
    for part in msg.walk():
        if part.is_multipart() or part.get_content_disposition() == "attachment":
            continue
        ctype = part.get_content_type()
        if ctype not in ("text/plain", "text/html"):
            continue
        try:
            payload = part.get_content()
        except Exception:  # noqa: BLE001
            continue
        if ctype == "text/plain" and not plain:
            plain = payload
        elif ctype == "text/html" and not html_part:
            html_part = payload
    if plain.strip():
        return plain
    txt = re.sub(r"(?is)<(script|style).*?</\1>", " ", html_part)
    txt = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li|h\d)>", "\n", txt)
    return re.sub(r"[ \t]{2,}", " ", html.unescape(re.sub(r"<[^>]+>", " ", txt)))


def parse(uid: int, raw: bytes) -> Mail:
    msg = email.message_from_bytes(raw, policy=policy.default)
    name, addr = parseaddr(_decode(msg.get("From")))
    try:
        when = parsedate_to_datetime(msg.get("Date")).timestamp()
    except Exception:  # noqa: BLE001
        when = 0.0
    auth = " ".join(str(h) for h in msg.get_all("Authentication-Results", [])).lower()
    return Mail(uid, _decode(name), addr.lower(), " ".join(_decode(msg.get("Subject")).split()), when, _text_of(msg), auth)


class Mailbox:
    """fetch(after_uid, since_days) -> new mail from the watched senders, oldest first."""

    def __init__(self, user: str, password: str, senders: list[str], host: str = "imap.gmail.com",
                 imap_factory: Callable | None = None, folder: str = "INBOX"):
        self.user, self.password, self.host, self.folder = user, password, host, folder
        self.senders = [s for s in senders if s]
        self.factory = imap_factory or (lambda h: imaplib.IMAP4_SSL(h, 993, timeout=25))

    def _criteria(self) -> list[str]:
        crit = [f'FROM "{self.senders[-1]}"']
        for s in reversed(self.senders[:-1]):
            crit = ["OR", f'FROM "{s}"'] + crit
        return crit

    def fetch(self, after_uid: int = 0, since_days: int = 3, now: datetime | None = None) -> list[Mail]:
        if not self.senders:
            return []
        try:
            m = self.factory(self.host)
            try:
                m.login(self.user, self.password)
            except imaplib.IMAP4.error as e:
                raise MailError("login", "Gmail refused the login") from e
            try:
                m.select(self.folder, readonly=True)                         # read-only: ODIN cannot change a thing
                crit = self._criteria()
                if after_uid:
                    crit = ["UID", f"{after_uid + 1}:*"] + crit
                else:
                    crit = ["SINCE", _imap_date((now or datetime.now()) - timedelta(days=since_days))] + crit
                typ, data = m.uid("SEARCH", None, *crit)
                uids = sorted(int(x) for x in (data[0] or b"").split()) if typ == "OK" else []
                uids = [u for u in uids if u > after_uid][-MAX_PER_POLL:]      # "n:*" always returns the newest, even if old
                out: list[Mail] = []
                for u in uids:
                    typ, parts = m.uid("FETCH", str(u), "(BODY.PEEK[])")
                    raw = next((p[1] for p in parts or [] if isinstance(p, tuple)), b"")
                    if typ == "OK" and raw:
                        out.append(parse(u, raw))
                return out
            finally:
                try:
                    m.logout()
                except Exception:  # noqa: BLE001
                    pass
        except MailError:
            raise
        except (OSError, imaplib.IMAP4.error, TimeoutError) as e:
            raise MailError("net", type(e).__name__) from e
