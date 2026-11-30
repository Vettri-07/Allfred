# Allfred features

Allfred's default assistant persona is called ODIN (a calm, stoic butler). Everything below is configurable in `config.toml`.

Rule one: the owner is in charge. ODIN never opposes him and asks when he needs something.

## Live now (all tested; tests/ has 25 test files, all pass)

| Duty | Say | Files |
|---|---|---|
| Reminders (survive restarts) | "remind me to call the site team tomorrow at 5 pm" / "remind me at 6 pm to send the invoice" | data/reminders.json |
| Short timers (unchanged) | "remind me in ten minutes to check the oven" | in memory |
| Deadline guard | "deadline airport cafe drawings friday" / "the proposal is due tomorrow at noon" | data/reminders.json |
| Read / delay / finish | "what is due" / "snooze that for 20 minutes" / "that is done" / "mark task 3 done" | |
| Claude's task queue | "ask Claude to fix the cafe drawing script" / "what is on Claude's list" | tasks-for-claude.md, data/tasks.json |
| NEEDS OWNER | "what needs me" (marks them seen, stops the pings) | tasks-for-claude.md |
| Morning report | "morning report" / "what happened overnight" | data/reports/morning-DATE.md |
| Memory keeper | "remember that ..." (note) / "what do you remember about X" / "forget the note about X" (asks first, keeps a dated copy) | data/notes.md |
| Idle-app closer | "which apps are idle" / "close idle apps" (asks first) | data/logs/idle-closer.log |
| Guard (alert only) | spoken when disk < 10% free, RAM high for 3 checks, battery <= 15%, Defender off | alert log in the morning report |
| Wellbeing | water every 2 h, eyes every 1 h, stand-up after 90 min, a word about sleep after 1 AM; only while you are at the keyboard. "snooze the water reminders for an hour" / "turn off health reminders" | |
| Phone ping | OFF until you set a topic (see below). "test the phone ping" | ntfy.sh |
| Night watch | `python tools/night_watch.py` reads night-watch.toml. NOT scheduled | data/logs/night-watch.log |

## Safety, as built

- Tiers (odin/tiers.py): free / ask once / ask twice (money, passwords, trades) / never. An action nobody classified asks first.
- Only the owner's own words can approve. Nothing read from a page, file or inbox can.
- Idle closer is in LOG mode: it only writes what it WOULD close. Protected: system apps, ODIN, terminals, VS Code, Ollama, Claude, anything busy on CPU, anything titled rendering / exporting / downloading / installing. Sleep time does not count as idle. WM_CLOSE only, never a kill, so an app with unsaved work asks you to save.
- Forget keeps a dated copy of the notes (data/notes.bak-*.md).
- Pings carry a short title only. Quiet hours 23:00-07:00 unless urgent. At most 6 an hour.
- Night watch only reads and reports. It never edits code. Commands are lists in a file the owner writes, never a shell string.

## How a NEEDS OWNER item flows

1. A script or Claude runs `python tools/odin_task.py escalate "title" "detail"` (night watch does it for login/code/captcha-type failures).
2. ODIN says it out loud when idle.
3. If the owner has not answered in 10 min: phone ping (if set up). 30 min: it goes under UNRESOLVED in the morning report.
4. "What needs me" or "that is handled" ends it.

When Claude finishes a task it writes `inbox/done-<id>.md`; ODIN ticks it off within a minute.

## Turn on the phone ping

`python tools/ping_setup.py`, install the ntfy app, subscribe to the topic, add `[ping] enabled = true` and `topic = ...` to config.toml, restart, say "test the phone ping".

## Not built yet (needs the owner)

Gatekeeper (replies to small things after a scam check), gig desk, errand runner, workshop assistant (Rhino/Grasshopper), games. Night-watch needs the list of programs. Idle closer needs a few days of log review before "close" mode. A bigger brain model (qwen3:8b or qwen3.5:9b) needs a yes before any download.

## Phone control (Discord DM) - built 2026-11-28

the owner orders ODIN from his Android through a private Discord chat with his own bot, the way Batman calls Alfred.

- Module `odin/remote.py`, off until `[remote] enabled = true` and `owner_id` are set. No new Python package: plain HTTPS, outbound only. Nothing listens on the PC.
- ODIN opens a DM between his bot and the owner and checks it every 4 seconds. Only the Discord account in `owner_id` can command him; anyone else is ignored.
- Orders go through the same router and actions as voice. Replies come back in the DM. NEEDS OWNER pings are also sent to the DM (`push_pings`).
- Never from the phone: pay, purchase, transfer, trade (ask_twice) and anything tier never are refused. Messages that look like a password, card number, CVV, OTP or seed phrase are refused. `quit` is refused (ODIN cannot be woken from the phone). A money question open at the laptop cannot be answered from the phone.
- Changes (ask_once) are confirmed with a yes on the phone. The approval window is 60 seconds.
- A message older than `max_age_min` (10) is not run, and ODIN says so. On the first start only new messages count, old ones are never replayed. A message is marked seen before it runs, so a crash never repeats a command.
- The bot token lives in `secrets\discord.token` (made by `python tools\discord_setup.py`), never in config.toml or the log. Setup steps: `python tools\discord_setup.py --help-steps`.
- Tests: `tests\test_remote.py` (Discord faked, 60 checks).
- The laptop must be awake and online. If it sleeps, orders wait in the DM and the old ones are refused as too old when it wakes.

### An example private Discord server layout
ANNOUNCEMENTS: announcements, morning-report | SCHEDULES: reminders, deadlines | CLAUDE WORK: claude-tasks, night-watch | YOU AND ODIN: orders, needs-owner | WORK DESK: gig-desk, errands, workshop | HEALTH AND GUARD: wellbeing, guard.
Wired 2026-11-30: `[remote.routes]` maps a kind of message to a channel name (today only `gig = "gig-desk"`; every other kind still goes to the DM), `[remote] listen` lists channels ODIN also reads the owner's orders from (today `gig-desk`). Channels are found by name (emoji prefixes are ignored), the list is cached 10 minutes, a missing or refused channel falls back to the DM, and a channel post @mentions the owner so the phone buzzes. Only the owner's account is obeyed in a channel too. Still to route: needs-owner, morning-report, reminders, guard, claude-tasks, night-watch.

### Setup notes (learned 2026-11-28 / 2026-11-30)
- Invite the bot with the `bot` scope and exactly three permissions: View Channels, Send Messages, Read Message History (permissions=68608).
- In the developer portal: Public Bot off, Message Content Intent on, Installation > Install Link = None (otherwise Save fails).
- `python tools\discord_setup.py`: at the user id prompt press Enter and ODIN finds the owner as the owner of the "ODIN HQ" server. `--show` makes the token visible while pasting.
- ODIN starts Ollama on his models folder when he wakes (`odin/ollama_boot.py`), and `tools/odin_toggle.pyw` (Desktop icon "ODIN") switches him on and off.

## Gig desk and gatekeeper - built 2026-11-30

ODIN reads the owner's Fiverr and Upwork notification emails, scam-checks them, drafts replies and tells him (voice, and the gig-desk channel with an @mention). He NEVER sends anything: there is no sending code, the mailbox is opened read-only (BODY.PEEK), and a draft is text the owner sends himself on the platform.

- Modules: `odin/mailbox.py` (read-only IMAP, Gmail app password), `odin/gigdesk.py` (classify, scam check, drafts, store `data/gigs.json`). Off until `[gigs] enabled = true`.
- Setup (the owner does it, ODIN never touches the password): turn on Google 2-Step Verification, make an app password at myaccount.google.com/apppasswords, then run `.venv\Scripts\python.exe tools\gmail_setup.py` (add `--show` if the paste is invisible). It tests the login, saves `secrets\gmail.token`, and sets `[gigs] enabled` and `email`.
- Polls every `poll_min` (5) minutes. Quiet hours (the `[ping]` ones) hold the telling, not the reading. Mail older than 36 h goes on the desk but is not announced. Two refused logins in a row stop the desk until setup is run again.
- Kinds: message, invite, offer, order, security, spoof, proposal, payment. Fiverr marketing mail is dropped.
- Gatekeeper: a sender that calls itself Fiverr/Upwork but is not (look-alike domain, or failed SPF/DKIM/DMARC) is a scam. Message text is checked for off-platform chat, outside payment, crypto, gift cards, pay-first fees, overpayment tricks, OTP/password requests, ID or bank details, claims to be platform staff, exe/apk files, outside links, urgency, and free sample work. A hard flag or two soft flags = "scam" (no draft is made, boss is told not to answer or click). One soft flag = "careful".
- Drafts: written by the local model for what the owner offers (`[gigs] services`). Never contain who he is, where he works or lives (the `never_say` words), a price, contact details or a platform change; an unsafe draft is retried once, then dropped. Standing rule: freelance messages give only the type of work he can deliver.
- Orders (voice, DM or the gig-desk channel): "any gig messages", "check my gigs" (reads the mail now), "draft a reply" / "reply to gig 3", "gig 3 is done", and "update" (schedule + gigs + what needs him + errors in the log).
- Tests: `tests\test_gigdesk.py`, `tests\test_remote_channels.py`.

## Boot message
On every start ODIN posts "ODIN is awake" to the owner's phone DM (retries for about 3 minutes until the network is up; not repeated within 5 minutes). Windows starts him from the Run key about 1-2 minutes after the desktop appears, and he has no screen presence until loaded, so the phone message is the signal.

## Claude feed (how Claude reports to the owner)
Claude never relays chat to Discord. It writes short briefings with `python tools/claude_update.py [--kind claude|needs|report|guard|night|reminder] "Title" "details"` (-> inbox/update-*.md). ODIN posts each to the routed channel within a minute, reads the title aloud, and keeps the last 30 for 'any updates', 'claude updates' and the briefing. Format: one title line with what changed, then Done / Open / Next. Never put passwords, codes or card numbers in an update: ODIN withholds anything that looks like one.


## Relay mode and the parked API brain
Brain stays local (backend = ollama). Claude as brain through the API is BUILT but parked (needs prepaid credit; see tools/claude_key_setup.py; turn on by setting backend = claude). Until then: whatever the owner types in #claude-tasks (config [remote] relay) is queued for Claude in tasks-for-claude.md and ODIN replies 'Passed to Claude, boss. Number N.'. At the start of every Claude session: read tasks-for-claude.md, do the open items, answer in Discord with tools/claude_update.py, then write inbox/done-N.md (first line = result) to tick the item off.
