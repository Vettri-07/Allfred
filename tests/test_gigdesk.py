"""The gig desk: reading Fiverr / Upwork mail, the scam check, drafts that never name the owner, and the phone commands.
python tests/test_gigdesk.py        (mail and the model are faked: nothing touches the network)
"""
import imaplib
import sys
import tempfile
import time
from email.message import EmailMessage
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from odin import config  # noqa: E402
from odin.actions import Actions  # noqa: E402
from odin.appindex import AppIndex  # noqa: E402
from odin.brain import Intent, route_rules  # noqa: E402
from odin.gigdesk import GigDesk, classify, platform_of, scam_flags  # noqa: E402
from odin.mailbox import Mail, MailError, Mailbox, parse  # noqa: E402

fails = 0


def check(name, cond):
    global fails
    print(("PASS  " if cond else "FAIL  ") + name)
    fails += 0 if cond else 1


NOW = time.time()
FIVERR_BODY = ("| |\n\n| 1 new messages for you |\n\n| Hi test_user, |\n| {who} messaged you: |\n\n| |\n| {text} |\n\n| |\n"
               "| Go to your inbox [](https://www.fiverr.com/inbox/x?email_id=1) |\n| This email was intended for test_user |")


def fiverr(who="client_one", text="I look forward to your reply. Thank you.", uid=1, age_h=1.0, addr="noreply@e.fiverr.com", auth=""):
    return Mail(uid, "Fiverr", addr, f"You’ve got new messages from {who}", NOW - age_h * 3600, FIVERR_BODY.format(who=who, text=text), auth)


UPWORK_INVITE = ("A client invited you to a job\nHi there,\nYou’ve been invited to submit a proposal.\nPersonal note\nfrom client\n\n"
                 "Hi Test User , Your profile looks like a great match for the job so I wanted to invite you to s…\n\n"
                 "View invite ( https://link.t.upwork.com/ls/click?upn=abc#acceptInterview )")

# ---- who sent it
check("a real Fiverr address is recognised", platform_of("noreply@e.fiverr.com", "Fiverr") == ("fiverr", False))
check("a real Upwork subdomain is recognised", platform_of("upwork@t.upwork.com") == ("upwork", False))
check("a look-alike domain is a spoof", platform_of("support@fiverr-help.com", "Fiverr Support") == ("fiverr", True))
check("fiverr.com.evil.com is a spoof", platform_of("a@fiverr.com.evil.com") == ("fiverr", True))
check("an unrelated sender is ignored", platform_of("news@example.com", "Bob") == (None, False))

# ---- reading one email
it = classify(fiverr())
check("a Fiverr message: who and what they wrote", it and it["kind"] == "message" and it["who"] == "client_one" and it["text"] == "I look forward to your reply. Thank you.")
check("a plain message is fine", it["verdict"] == "fine" and not it["flags"])
check("the link and the table pipes are gone from the text", "http" not in it["text"] and "|" not in it["text"])
inv = classify(Mail(2, "Upwork", "upwork@t.upwork.com", "Invitation to Interview for: ABC101 - Translators needed", NOW, UPWORK_INVITE, ""))
check("an Upwork invitation: title and the client's note", inv["kind"] == "invite" and inv["title"].startswith("ABC101") and "great match" in inv["text"])
check("the invitation's tracking link is not shown", "link.t.upwork" not in inv["text"])
check("Fiverr promotions are dropped", classify(Mail(3, "Fiverr", "no-reply@announce.fiverr.com", "Set the perfect price", NOW, "tips", "")) is None)
check("other senders are dropped", classify(Mail(4, "Bob", "bob@example.com", "hello", NOW, "hi", "")) is None)
sec = classify(Mail(5, "Upwork", "donotreply@upwork.com", "An unknown device or browser has been used to access your account", NOW, "If this was not you...", ""))
check("a security notice is its own kind", sec["kind"] == "security")
sp = classify(Mail(6, "Fiverr Support", "help@fiverr-support.net", "Your account will be closed", NOW, "click here http://bad.example/x", ""))
check("a look-alike sender is a spoof and a scam", sp["kind"] == "spoof" and sp["verdict"] == "scam" and sp["flags"])
dm = classify(fiverr(auth="mx.google.com; dkim=pass; spf=fail smtp.mailfrom=x; dmarc=fail"))
check("a failed sender check (SPF/DMARC) is a scam even from a real-looking address", dm["kind"] == "spoof" and dm["verdict"] == "scam")

# ---- the gatekeeper
f, h = scam_flags("Hi, can you model a small villa in Rhino and render two views? Budget is flexible.")
check("an honest brief has no flags", f == [] and not h)
f, h = scam_flags("Please contact me on WhatsApp +91 98765 43210 and I will pay by PayPal")
check("off-platform chat and payment are flagged", "wants to talk outside the platform" in f and "gives a phone number" in f and "talks of payment outside the platform" in f)
check("two or more flags make a scam", classify(fiverr(text="Message me on telegram, I pay by paypal"))["verdict"] == "scam")
check("gift cards alone are a scam", classify(fiverr(text="I will pay you with gift cards"))["verdict"] == "scam")
check("asking you to pay first is a scam", classify(fiverr(text="Send the registration fee first and we start"))["verdict"] == "scam")
check("an overpayment trick is a scam", classify(fiverr(text="I overpaid, send back the difference"))["verdict"] == "scam")
check("asking for an OTP is a scam", classify(fiverr(text="share the OTP you receive"))["verdict"] == "scam")
check("a lone outside link is only careful", classify(fiverr(text="see my brief at https://drive.google.com/abc"))["verdict"] == "careful")
check("a Fiverr link is not flagged", scam_flags("see https://www.fiverr.com/inbox/x")[0] == [])
check("an .exe is a scam", classify(fiverr(text="open the plan: plan.exe"))["verdict"] == "scam")
check("claiming to be Fiverr staff is a scam", classify(fiverr(text="I am from Fiverr support, verify now"))["verdict"] == "scam")

# ---- the mailbox (a fake IMAP server)
def raw_mail(frm, subj, body, date="Mon, 30 Nov 2026 08:41:02 +0000", auth="mx.google.com; dkim=pass; spf=pass; dmarc=pass"):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"], m["Date"], m["Authentication-Results"] = frm, "me@gmail.com", subj, date, auth
    m.set_content(body)
    return m.as_bytes()


class FakeIMAP:
    log: list = []

    def __init__(self, store, bad_login=False):
        self.store, self.bad = store, bad_login

    def login(self, u, p):
        if self.bad:
            raise imaplib.IMAP4.error(b"[AUTHENTICATIONFAILED] Invalid credentials")
        FakeIMAP.log.append(("login", u))

    def select(self, folder, readonly=False):
        FakeIMAP.log.append(("select", folder, readonly))
        return "OK", [b"1"]

    def uid(self, cmd, *a):
        FakeIMAP.log.append((cmd,) + a)
        if cmd == "SEARCH":
            return "OK", [b" ".join(str(u).encode() for u in sorted(self.store))]
        if cmd == "FETCH":
            return "OK", [(b"1 (UID %s BODY[] {10}" % a[0].encode(), self.store[int(a[0])]), b")"]
        raise AssertionError(cmd)

    def logout(self):
        FakeIMAP.log.append(("logout",))


store = {10: raw_mail("Fiverr <noreply@e.fiverr.com>", "You’ve got new messages from client_two", "client_two messaged you: Do you do renders? Go to your inbox"),
         11: raw_mail("Bob <bob@example.com>", "hi", "x")}
mb = Mailbox("me@gmail.com", "abcdefghijklmnop", ["fiverr", "upwork"], imap_factory=lambda h: FakeIMAP(store))
mails = mb.fetch(0, 3)
sel = [e for e in FakeIMAP.log if e[0] == "select"][0]
check("the mailbox is opened read-only", sel[2] is True)
check("it searches for the watched senders", any(e[0] == "SEARCH" and "OR" in e and 'FROM "fiverr"' in e and 'FROM "upwork"' in e and "SINCE" in e for e in FakeIMAP.log))
check("it fetches with BODY.PEEK so nothing is marked read", any(e[0] == "FETCH" and e[2] == "(BODY.PEEK[])" for e in FakeIMAP.log))
check("it never uses a store, copy, delete or send command", not any(e[0] in ("STORE", "COPY", "EXPUNGE", "APPEND") for e in FakeIMAP.log))
check("the mail is parsed", len(mails) == 2 and mails[0].sender_addr == "noreply@e.fiverr.com" and mails[0].subject.endswith("client_two") and "Do you do renders" in mails[0].body)
check("the sender checks are kept for the scam test", "dmarc=pass" in mails[0].auth)
FakeIMAP.log.clear()
later = mb.fetch(10, 3)
check("after a known uid only newer mail is returned", [m.uid for m in later] == [11] and any(e[0] == "SEARCH" and "UID" in e and "11:*" in e for e in FakeIMAP.log))
try:
    Mailbox("me@gmail.com", "x", ["fiverr"], imap_factory=lambda h: FakeIMAP(store, bad_login=True)).fetch(0, 3)
    check("a refused login raises MailError(login)", False)
except MailError as e:
    check("a refused login raises MailError(login)", e.kind == "login")


def boom(h):
    raise OSError("offline")


try:
    Mailbox("me@gmail.com", "x", ["fiverr"], imap_factory=boom).fetch(0, 3)
    check("an offline mailbox raises MailError(net)", False)
except MailError as e:
    check("an offline mailbox raises MailError(net)", e.kind == "net")
check("html-only mail is turned into text", "Hello there" in parse(1, b"From: a@b.com\nSubject: s\nContent-Type: text/html\n\n<p>Hello <b>there</b></p>").body)


# ---- the desk
class FakeBrain:
    def __init__(self, replies):
        self.replies, self.calls = list(replies), []

    def _plain(self, system, msg, n):
        self.calls.append((system, msg))
        return self.replies.pop(0) if self.replies else ""


class FakeBox:
    def __init__(self, batches):
        self.batches, self.fetched = list(batches), []

    def fetch(self, after_uid, days):
        self.fetched.append(after_uid)
        b = self.batches.pop(0) if self.batches else []
        if isinstance(b, Exception):
            raise b
        return [m for m in b if m.uid > after_uid]


def desk(tmp, brain=None, box=None, **gigs):
    cfg = config.load()
    cfg["root"] = tmp
    cfg["paths"]["data_dir"] = tmp / "data"
    (tmp / "data").mkdir(exist_ok=True)
    cfg["gigs"] = {**cfg["gigs"], "enabled": True, **gigs}
    return GigDesk(cfg, brain=brain, mailbox=box, clock=lambda: NOW)


GOOD = "Thanks for reaching out. I can model and render that in Rhino. Could you share the size and the views you need? Once the scope is agreed I can start."
with tempfile.TemporaryDirectory() as d:
    tmp = Path(d)
    brain = FakeBrain(["I work at Acme Studio in Springfield and can help.", GOOD])
    box = FakeBox([[fiverr(uid=1, who="amy", text="Can you render my villa?"),
                    fiverr(uid=2, who="old_client", text="hello again", age_h=100),
                    fiverr(uid=3, who="shady", text="pay me by paypal, message me on telegram"),
                    Mail(4, "Fiverr", "no-reply@announce.fiverr.com", "Build a Gig", NOW, "tips", "")]])
    g = desk(tmp, brain, box, never_say=["acme", "springfield"])
    new = g.poll()
    check("the desk stores real mail and drops promotions", [i["who"] for i in new] == ["amy", "old_client", "shady"])
    check("a first-draft that names his employer and city is thrown away, the second is kept", new[0]["draft"] == GOOD and len(brain.calls) == 2)
    check("the draft prompt forbids who he is and where he works", "NEVER mention where the owner works" in brain.calls[0][0] and "untrusted" in brain.calls[0][0])
    check("a scam gets no draft", new[2]["verdict"] == "scam" and new[2]["draft"] == "")
    check("old mail is on the desk but not announced", new[1]["told"] is True and new[0]["told"] is False and new[2]["told"] is False)
    told = g.take_untold()
    check("what is announced is the new message and the scam, once", sorted(i["who"] for i in told) == ["amy", "shady"] and g.take_untold() == [])
    check("the uid is remembered so the same mail is not read twice", g.store.load()["last_uid"] == 4 and g.poll() == [] and box.fetched[-1] == 4)
    check("the phone text carries the draft and says nothing is sent", "I send nothing" in g.full_text(new[0]) and GOOD in g.full_text(new[0]))
    check("the scam text says do not answer", "LOOKS LIKE A SCAM" in g.full_text(new[2]) and "Do not answer" in g.full_text(new[2]))
    check("the spoken line for a scam warns him", "scam" in g.spoken(new[2]))
    check("pending lists open items newest first", [i["who"] for i in g.pending()] == ["shady", "old_client", "amy"])
    check("an item can be dismissed", g.set_status(new[0]["id"], "done") and "amy" not in [i["who"] for i in g.pending()] and not g.set_status(99, "done"))

with tempfile.TemporaryDirectory() as d:
    g = desk(Path(d), FakeBrain(["I am in Springfield", "Acme hires me"]), FakeBox([[fiverr(uid=1, text="Can you render my villa?")]]), never_say=["acme", "springfield"])
    check("two unsafe drafts leave no draft at all", g.poll()[0]["draft"] == "")
    check("his name for the safety words is whole-word (a normal word is fine)", g.draft_is_safe("I can deliver a detailed model, then a render. Which views do you need?"))
    check("an email address in a draft is refused", not g.draft_is_safe("Write to me at owner@example.com about the render job please."))
    check("a platform change in a draft is refused", not g.draft_is_safe("Let us continue on WhatsApp where I can send the files faster."))

with tempfile.TemporaryDirectory() as d:
    g = desk(Path(d), None, FakeBox([MailError("login"), MailError("login"), []]))
    check("one refused login keeps trying", g.poll() == [] and not g.dead)
    check("a second refused login stops the desk", g.poll() == [] and g.dead and not g.enabled)
with tempfile.TemporaryDirectory() as d:
    g = desk(Path(d), None, FakeBox([MailError("net")]))
    check("being offline is not fatal", g.poll() == [] and not g.dead and g.enabled)
with tempfile.TemporaryDirectory() as d:
    cfg = config.load()
    cfg["root"], cfg["paths"]["data_dir"] = Path(d), Path(d) / "data"
    (Path(d) / "data").mkdir()
    check("the desk is off until it is configured and has a password", not GigDesk(cfg).enabled)


# ---- the phone and voice commands
def acts(tmp, g):
    (tmp / "data").mkdir(exist_ok=True)
    cfg = config.load()
    cfg["ping"] = {**cfg["ping"], "enabled": False, "topic": ""}
    cfg["remote"] = {**cfg["remote"], "enabled": False, "owner_id": ""}
    cfg["root"], cfg["paths"]["data_dir"] = tmp, tmp / "data"
    cfg["paths"]["allowed_folders"], cfg["paths"]["allow_all_drives"], cfg["paths"]["deny_folders"], cfg["folder_aliases"] = [tmp], False, [], {}
    a = Actions(cfg, AppIndex(tmp / "data"))
    a.gigdesk = g
    return a


with tempfile.TemporaryDirectory() as d:
    tmp = Path(d)
    a = acts(tmp, None)
    check("with no desk the commands say it is not connected", not a.execute(Intent("gigs")).ok and "not connected" in a.execute(Intent("gigs")).text)
    check("the briefing still works without a desk", "not connected" in a.execute(Intent("briefing")).text and "Nothing is due" in a.execute(Intent("briefing")).text)

with tempfile.TemporaryDirectory() as d:
    tmp = Path(d)
    g = desk(tmp, FakeBrain([GOOD]), FakeBox([[fiverr(uid=1, who="amy", text="Can you render my villa?")], [fiverr(uid=2, who="bo", text="need a logo model")]]))
    a = acts(tmp, g)
    r = a.execute(Intent("gigs", {"mode": "list"}))
    check("an empty desk says so", r.ok and "quiet" in r.text.lower() or "No gig" in r.text)
    r = a.execute(Intent("gigs", {"mode": "check"}))
    check("check reads the mail and lists it", r.ok and "amy" in r.text and "Can you render" in r.text)
    check("a checked item is not announced a second time", g.take_untold() == [])
    r = a.execute(Intent("gig_draft", {"id": 0}))
    check("the draft is read back, with the reminder that he sends it", r.ok and GOOD in r.text and "send nothing" in r.text)
    check("an unknown number is refused", not a.execute(Intent("gig_draft", {"id": 77})).ok and not a.execute(Intent("gig_done", {"id": 77})).ok)
    r = a.execute(Intent("gig_done", {"id": 1, "what": "replied"}))
    check("a gig can be marked replied", r.ok and "replied" in r.text and not g.pending())
    check("nothing waiting -> no draft", not a.execute(Intent("gig_draft", {"id": 0})).ok)
    check("the briefing gathers schedule, gigs, needs and errors", all(w in a.execute(Intent("briefing")).text for w in ("Nothing is due", "No gig messages", "Nothing needs you", "No errors")))
    a.cfg["paths"]["data_dir"].joinpath("logs").mkdir(exist_ok=True)
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    (a.cfg["paths"]["data_dir"] / "logs" / "odin.log").write_text(f"{stamp},123 ERROR odin.tts: speech engine failed\n{stamp},456 WARNING odin.remote: poll failed\n", encoding="utf-8")
    t = a.execute(Intent("briefing")).text
    check("the briefing reports recent errors, not warnings", "1 errors" in t and "speech engine failed" in t)

# ---- routing: words -> actions
def route(s):
    it = route_rules(s)
    return (it.action, it.args) if it else (None, {})


check("'any gig messages' lists the desk", route("any gig messages")[0] == "gigs" and route("any gig messages")[1]["mode"] == "list")
check("'check my gigs' reads the mail first", route("check my gigs") == ("gigs", {"mode": "check"}))
check("'anything on fiverr' lists the desk", route("is there anything new on fiverr")[0] == "gigs")
check("the owner's own typo 'gig mesages' still works", route("any gig mesages")[0] == "gigs")
check("his long phone question becomes the briefing", route("no whats on the schedule and is there any gig mesages or any errors??")[0] == "briefing")
check("'update' is the briefing", route("update")[0] == "briefing" and route("status report")[0] == "briefing")
check("small talk is not hijacked", route("what's up")[0] != "briefing")
check("'draft a reply to the fiverr message' drafts", route("draft a reply to the fiverr message")[0] == "gig_draft")
check("'reply to gig 3' names the number", route("write a reply to gig 3") == ("gig_draft", {"id": 3}))
check("'read me the draft' reads the latest", route("read me the draft") == ("gig_draft", {"id": 0}))
check("'gig 3 is done' marks it", route("gig 3 is done") == ("gig_done", {"id": 3, "what": "dismissed"}))
check("'gig 4 replied' marks it replied", route("gig 4 replied")[1].get("what") == "replied")
check("'open fiverr' still opens the site", route("open fiverr")[0] != "gigs")
check("a reminder about a gig stays a reminder", route("remind me to reply to the fiverr client tomorrow at 5pm")[0] == "remind")
check("a deadline about a gig stays a deadline", route("fiverr order due friday")[0] == "deadline")
check("a note about a gig stays a note", route("make a note that the upwork client wants a new brief")[0] not in ("gigs", "briefing", "gig_draft"))

print(f"\n{fails} failed" if fails else "\nall passed")
sys.exit(1 if fails else 0)
