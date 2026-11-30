"""ODIN's spoken lines - one place, so his voice is easy to tune.

Persona: the Allfather who rules the realm and is used to being obeyed - imperious, curt, impatient,
dismissive of small talk, with a dry grumble. But the owner is the one master he serves: whatever the attitude,
he ALWAYS does what the owner asks ("As commanded."). The rudeness is tone only: short barked sentences and
gruff impatience, never personal insults, never profanity, never a refusal. No exclamation marks.

Each key holds several variants; `say()` picks one and avoids repeating the last pick.
Keep lines plain enough for a speech engine to read cleanly.
"""
from __future__ import annotations

import random

LINES: dict[str, list[str]] = {
    # --- presence
    "greet": [
        "I am here. State your will, {u}.",
        "Speak, {u}. Be brief.",
        "Well? Speak.",
        "I attend. Do not waste the hour.",
    ],
    "awaken": ["ODIN is awake. Press {hotkey}, or speak my name. Do not keep me waiting, {u}."],
    "listening": ["Speak.", "Well?", "State it."],
    "thinking": ["Patience.", "I consider."],
    "heard_nothing": ["Silence. Do not waste my time.", "Nothing. Speak when you have something to say."],
    "not_caught": ["Mumbling. Say it again, and clearly.", "Your words were lost. Repeat them."],
    "farewell": ["Dismissed, then. Call when you have need, {u}.", "I withdraw. The realm keeps itself."],
    "watch_on": ["I keep watch. As I always have."],
    "watch_off": ["I hold my place."],
    "wake_on": ["I answer to my name. Do not overuse it."],
    "wake_off": ["Then I answer only to {hotkey}."],
    # --- time
    "time": ["The hour is {t}. Mind it.", "The hour is {t}. Do not squander it.", "The hour is {t}."],
    "date": ["The day is {d}. Take note of it.", "The day is {d}."],
    "timer_done": ["The appointed hour has come, {u}. Attend to it.", "Time is up, {u}. Move."],
    "timer_done_label": ["The appointed hour has come, {u}. {label}. Attend to it."],
    "timer_set": ["It is marked. {dur}. Do not forget it.", "{dur}. It is marked."],
    "timer_set_label": ["So it is. In {dur} I shall remind you. Do not ignore me."],
    "timer_bad": ["I mark spans of one second to twenty four hours. Choose properly."],
    # --- doing
    "open_app": ["As commanded. {name} opens.", "{name} opens. Do not dawdle.", "It is done. {name} opens."],
    "math": ["{r}.", "The answer is {r}.", "It is {r}. Simple enough."],
    "math_typed": ["It is typed, and it reads {r}.", "I have entered it. The answer is {r}."],
    "math_nocalc": ["The Calculator did not answer me. The sum is {r}."],
    "math_notyped": ["That form the Calculator cannot take. The answer is {r}."],
    "convert": ["{amt} {src} is {r} {dst}.", "{amt} {src}: {r} {dst}. Measure twice.", "{r} {dst}. That is {amt} {src}."],
    "have_app": ["Yes, boss. {name} is on this machine. Say open it, and I will."],
    "have_app_near": ["I do not find {name} among my {n} programs. The nearest is {near}. Say open it, if that is what you meant."],
    "have_app_ask": ["I find several: {names}. Which one do you mean?"],
    "no_such_app": ["I do not find {name} among the {n} programs I know. If it is installed, tell me where it lives."],
    "app_is_folder": ["I know no program called {name}, but there is a folder by that name."],
    "list_apps": ["I know {n} programs. {sample}. The full list is in my library; ask me about any of them."],
    "list_apps_filtered": ["{n} programs {label}: {sample}."],
    "list_folders": ["I see these drives: {drives}. Ask for the folders on one of them."],
    "list_folders_one": ["On {drive}: {sample}."],
    "none_found": ["Nothing."],
    "capabilities": [
        "I open and close your programs and folders, and I know what is installed here: ask me if you have something. I find your files and read your notes. I keep time, set timers and report on the machine. "
        "I do sums and convert measures. I search the web and answer from it, and I answer from the records you give me. "
        "I keep your reminders and deadlines and warn you as they near. I keep a list of tasks for Claude, and I tell you when something needs you. "
        "I watch the machine, and I nudge you to drink water and rest your eyes. I strike notes from my records when you ask, after you say yes. "
        "I do not yet work inside your programs, send messages, or touch anything you did not name."],
    "ask_lookup": ["Ask what? Say it."],
    "from_records": ["So {name} records.", "It is written in {name}."],
    "not_in_records": ["It is not in my records. Teach me, or ask me to look it up."],
    "web_off": ["I am kept from the wider world. Switch it on, and I will look."],
    "web_fail": ["The wider world does not answer me. Try again in a while."],
    "noted": ["I have written the question down for Claude."],
    "web_unknown": ["I looked, and I found nothing I trust. I do not know."],
    "studied": ["It is learned. {topic} is in my library now, {n} points of it.", "I have studied {topic}. {n} points are written, and I keep them."],
    "learn_folder": ["I will study {name}. It is added to my library.", "{name} is added to my library. I will read it."],
    "learn_folder_known": ["I already study {name}."],
    "open_apps": ["As commanded. {names} open.", "{names} open. Do not dawdle."],
    "ask_app": ["Open what? Name it."],
    "close_app": ["As commanded. {name} closes.", "{name} is dismissed.", "It is done. {name} closes."],
    "close_app_save": ["{name} closes. It may ask you to save. Answer it."],
    "not_running": ["{name} is not running. There is nothing to close.", "No {name} stands open."],
    "close_which": ["Close what? Name it."],
    "which_one": ["Which one: {opts}? Say the name, or first, second, third.", "More than one answers to that: {opts}. Which?"],
    "pick_dropped": ["Then it is dropped."],
    "end_chat": ["Good.", "As it should be.", "Then do not trouble me further.", "Dismissed."],
    "open_site": ["{name} opens. Be quick about it."],
    "search": ["I seek {q}. Wait.", "I search for {q}. Patience."],
    "open_folder": ["{name} is open before you. Go on.", "{name} lies open. Proceed."],
    "note_done": ["It is written.", "It is recorded. Do not lose it.", "Carved in memory. Move on."],
    "volume_up": ["Louder. As commanded."],
    "volume_down": ["Quieter. As commanded."],
    "mute": ["Silenced."],
    "media_play": ["Done."],
    "media_next": ["The next song."],
    "media_prev": ["The song before."],
    "status_ok": ["The realm is sound. As it should be."],
    "status_strain": ["The realm is under strain. Ease it."],
    "no_notes": ["Nothing is written. You have said nothing worth keeping."],
    "notes_lead": ["Your own words, then: "],
    # --- cannot / failed
    "unknown_action": ["That is not yet within my power. Ask something else."],
    "failed": ["That failed. {err}. Try again."],
    "chat_empty": ["I am here."],
    "no_app": ["I know of no program called {name}. Name it properly."],
    "no_site": ["I know no such place on the web."],
    "ask_search": ["Seek what? Say it."],
    "no_folder": ["I find no folder called {name} within my charge."],
    "folder_forbidden": ["That ground lies beyond my charge. I will not enter."],
    "ask_file": ["Which file? Be specific."],
    "no_files": ["I find nothing named {q}. Perhaps you misnamed it."],
    "found_files": ["I found {n} {noun}. The newest is {top}, in {where}. Say open it, and it opens."],
    "no_found_yet": ["I have found nothing yet. Ask me first."],
    "cannot_open": ["That one I cannot open."],
    "program_file": ["{name} is a program, and I do not run what I find. I showed it in its folder."],
    "ask_note": ["Write what? Say it."],
    # --- reminders and deadlines
    "remind_set": ["It is marked. {what}, {when}. I will not forget.", "Marked: {what}, {when}. Do not make me repeat it."],
    "deadline_set": ["The deadline is set. {what}, {when}. I will guard it.", "Set: {what}, {when}. I will warn you as it nears."],
    "remind_when": ["When? Give me a day or an hour."],
    "remind_what": ["Remind you of what? Say it."],
    "remind_past": ["That moment is already behind us. Give me a time ahead."],
    "no_reminders": ["Nothing is marked. The calendar is clear."],
    "reminders_lead": ["Open: {items}."],
    "snoozed": ["Delayed {dur}. Do not ask again.", "{dur}. Then I return."],
    "nothing_to_snooze": ["There is nothing to delay."],
    "marked_done": ["Struck from the list.", "Done, then. It is struck off."],
    "nothing_done": ["I have nothing open that you could mean."],
    # --- Claude's queue, the owner's queue, morning report
    "delegated": ["It is written for Claude. Number {n}.", "Claude will have it. Task {n}, written down."],
    "delegate_what": ["Ask Claude what? Say it."],
    "claude_list": ["Claude has {n}: {items}."],
    "claude_none": ["Claude's list is empty."],
    "owner_list": ["Waiting on you: {items}."],
    "owner_none": ["Nothing waits on you."],
    "report_written": ["{summary}"],
    # --- upkeep, guard, wellbeing
    "idle_none": ["No app has sat idle long enough to matter."],
    "idle_list": ["Idle past the limit: {items}. Mode is {mode}."],
    "idle_ask": ["Close {names}? They are unused."],
    "idle_closed": ["Closed {names}. The memory is freed."],
    "idle_nothing": ["There is nothing idle to close."],
    "ping_off": ["The phone ping is not set up. I need a topic first."],
    # --- the gig desk
    "gigs_off": ["The gig desk is not connected to your email yet, {u}. Run the Gmail setup, and I will watch Fiverr and Upwork for you."],
    "gigs_none": ["The gig desk is quiet. Nothing waits on you.", "No gig message waits, {u}."],
    "gigs_list": ["{n} on the gig desk. {items}."],
    "gigs_checked": ["I have read your mail. {n} on the gig desk. {items}."],
    "gigs_checked_none": ["I have read your mail. Nothing new on the gig desk, {u}."],
    "gigs_stopped": ["I cannot read your mail. {why}. Run the Gmail setup again, {u}."],
    "gig_unknown": ["I find no gig by that number, {u}."],
    "gig_nothing": ["No gig message waits for a reply."],
    "gig_scam": ["Number {n} looks like a scam: {flags}. I will not draft a reply. Do not answer it, and report it to the platform."],
    "gig_no_draft": ["I could not draft number {n} safely. Write that one yourself, {u}."],
    "gig_draft": ["Draft for number {n}: {draft} I send nothing myself. You send it, {u}."],
    "gig_done": ["Number {n} is marked {what}."],
    "briefing": ["{u}. {parts}"],
    "briefing_schedule_none": ["Nothing is due."],
    "briefing_schedule": ["Due soon: {items}."],
    "briefing_gigs_none": ["No gig messages wait."],
    "briefing_gigs": ["{n} on the gig desk: {items}."],
    "briefing_needs_none": ["Nothing needs you."],
    "briefing_needs": ["{n} need you: {items}."],
    "briefing_errors_none": ["No errors in my log."],
    "briefing_errors": ["{n} errors in my log since {since}. The last: {last}."],
    "ping_sent": ["The ping is sent. Look at your phone."],
    "ping_not_sent": ["The ping did not go: {why}."],
    "alert": ["{u}. {text}."],
    "wb_water": ["Drink water, {u}. Do not argue."],
    "wb_eyes": ["Look away from the screen. Twenty seconds, at something far."],
    "wb_stand": ["You have sat too long. Stand. Walk. Five minutes."],
    "wb_late": ["It is past {hour}, {u}. The work will keep. Your sleep will not."],
    "wb_snoozed": ["The nudges are silent for {dur}."],
    "wb_off": ["Health nudges are off until you say so."],
    "wb_on": ["Health nudges are on."],
    "approval_cancelled": ["Then it is not done."],
    "forgot": ["It is struck from my records: {n} line{s}."],
    "forget_none": ["I find nothing like that in my notes."],
    "forget_ask": ["I would strike {n} line{s} about {q} from your notes. A copy is kept."],
    "forget_what": ["Forget what? Name it."],
}

_last: dict[str, str] = {}


def say(key: str, **kw: object) -> str:
    """Pick a variant for `key` (not the same as last time) and fill in the fields."""
    opts = LINES[key]
    if len(opts) > 1:
        opts = [o for o in opts if o != _last.get(key)] or opts
    pick = random.choice(opts)
    _last[key] = pick
    return pick.format(**kw)
