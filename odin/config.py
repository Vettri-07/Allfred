"""Settings loader: built-in defaults, overridden by config.toml in the project root."""
from __future__ import annotations

import copy
import os
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

DEFAULTS: dict = {
    "user_name": "boss",
    "brain": {
        "backend": "ollama",
        "url": "http://127.0.0.1:11434",
        "model": "qwen3.5:4b",
        "keep_alive": "10m",
        "timeout_s": 90,
        "history_turns": 6,
        # Claude as ODIN's brain: set backend = "claude" after tools/claude_key_setup.py has saved the key (secrets/anthropic.key)
        "claude_model": "claude-haiku-5-5",
        "claude_key_file": "secrets/anthropic.key",
        "claude_daily_cap": 200,         # most Claude calls per day; past it the local model answers until midnight
        "fallback_local": True,          # if Claude cannot be reached, think locally instead of failing
    },
    "voice": {
        "hotkey": "ctrl+shift+space",
        "hotkey_fallbacks": ["ctrl+alt+space", "ctrl+alt+o"],
        "mic": "",
        "whisper_model": "small.en",
        "whisper_device": "cpu",
        "whisper_compute": "int8",
        "silence_s": 1.1,
        "max_record_s": 12,
        "no_speech_timeout_s": 6,
        "speak": True,
        "tts_engine": "kokoro",
        "tts_voice": "Ravi",
        "tts_rate": -0.1,
        "tts_pitch": -0.2,
        "tts_volume": 1.0,
        "wake_word": True,
        "wake_model": "base.en",
        "fast_commands": True,
        "wake_max_s": 6.0,
        "wake_silence_s": 0.9,
        "wake_max_per_min": 10,
        "kokoro_voice": "bm_lewis",
        "kokoro_speed": 0.82,
        "god_pitch": 0.90,
        "god_bass": 0.35,
        "god_reverb": 0.20,
        "preload_stt": True,
        "conversation": True,        # after he answers he keeps listening for you, no need to say "Odin" again
        "followup_s": 7.0,           # how long he waits for you to speak again
        "followup_max_turns": 6,     # replies in a row before he goes back to waiting for his name
    },
    "web": {"enabled": True, "timeout_s": 7.0, "sources": 4, "remember": True},
    "tiers": {},                      # override approval tiers, e.g. {"ask_once": ["note"]}; see odin/tiers.py
    "tasks": {                        # the NEEDS OWNER clock: phone ping, then UNRESOLVED in the morning report
        "ping_after_min": 10,
        "unresolved_after_min": 30,
    },
    "ping": {                         # phone ping via ntfy.sh. OFF until enabled = true and a long random topic is set
        "enabled": False,
        "topic": "",                  # python tools/ping_setup.py makes one
        "server": "https://ntfy.sh",
        "quiet_start": "23:00",
        "quiet_end": "07:00",
        "max_per_hour": 6,
    },
    "remote": {                       # control ODIN from the phone through a private Discord DM (odin/remote.py). OFF until set up
        "enabled": False,
        "owner_id": "",               # the owner's Discord user id (numbers only). Only this account may command ODIN
        "token_file": "secrets/discord.token",   # made by tools/discord_setup.py; the token is never kept in this file
        "poll_s": 4,
        "max_age_min": 10,            # an older message is not run (the laptop may have been asleep)
        "push_pings": True,           # also send the NEEDS OWNER pings to the Discord DM
        "guild_id": "",               # the ODIN HQ server; empty = found by name (the server with "odin" in its name that the bot is in)
        "routes": {},                 # kind -> channel name, over the defaults in odin/remote.py (gig = gig-desk, needs = needs-owner, ...)
        "listen": [],                 # channel names ODIN also reads the owner's orders from, besides the DM, e.g. ["gig-desk", "needs-owner"]
    },
    "gigs": {                         # the gig desk + gatekeeper: reads Fiverr/Upwork notification emails (odin/gigdesk.py). OFF until set up
        "enabled": False,
        "email": "",                  # the Gmail address; the app password lives in secrets/gmail.token (tools/gmail_setup.py), never here
        "token_file": "secrets/gmail.token",
        "poll_min": 5,
        "lookback_days": 3,           # first look: mail this many days back
        "announce_hours": 36,         # mail older than this is put on the desk but not announced
        "services": "",               # what drafts say the owner offers; empty = the built-in line
        "never_say": [],              # words a draft must never contain; your own list (employer, city, school...); empty = no extra words checked
    },
    "upkeep": {
        "enabled": True,
        "idle_closer": "log",         # "log" = only record what it would close; "close" = really close (polite WM_CLOSE only)
        "idle_hours": 5.0,            # an app unused this long is a candidate
        "protected": [],              # extra apps never touched, e.g. ["Rhino", "Revit"]. System apps, ODIN and dev tools are always protected
        "protected_paths": [],        # extra folders whose apps are never touched (games and launchers are always protected)
        "sweep_min": 15,              # how often it looks
        "guard": True,                # watch disk, RAM, battery, Defender (alert only)
    },
    "wellbeing": {                    # water / eyes / stand-up nudges, only while you are at the keyboard
        "enabled": True,
        "water_min": 120,
        "eyes_min": 60,
        "stand_min": 90,
        "late_hour": 1,               # from this hour until 5 AM, one word about sleep
        "min_gap_min": 20,
    },
    "knowledge": {"folders": []},     # extra folders to study; <ODIN>/knowledge is always read
    "companion": {"patrol": True, "speed": 1.4, "scale": 1.0, "greet_on_start": True},
    "apps": {"browser": "Dia", "browser_path": "~/AppData/Local/Microsoft/WindowsApps/Dia.exe"},
    "keepalive": {                    # start Dia (only start, never close) so Claude's scheduled browser tasks find it open. See odin/launcher.py
        "enabled": False,
        "on_start": True,             # also when ODIN itself starts
        "times": [],                  # 24-hour "HH:MM", e.g. ["11:37", "14:13"]; started only if not already running
        "grace_min": 10,              # laptop asleep at that time? still starts it up to this many minutes late
        "exe_names": ["dia.exe"],     # process name(s) that mean "already running"
    },
    "paths": {
        "data_dir": "data",
        "allowed_folders": ["~/Documents", "~/Downloads", "~/Desktop", "~/Pictures"],
        "allow_all_drives": False,   # True = every folder on every internal drive, except deny_folders
        "deny_folders": ["C:/Windows", "C:/Program Files", "C:/Program Files (x86)", "C:/ProgramData", "~/AppData", "~/.ssh", "~/.aws", "~/.gnupg"],
    },
    "app_aliases": {"vs code": "visual studio code", "vscode": "visual studio code", "cad": "autocad", "ps": "photoshop"},
    "folder_aliases": {
        "downloads": "~/Downloads",
        "documents": "~/Documents",
        "desktop": "~/Desktop",
        "pictures": "~/Pictures",
    },
}


def _merge(base: dict, over: dict) -> dict:
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _merge(base[k], v)
        else:
            base[k] = v
    return base


def _path(s: str) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(str(s)))).resolve()


def load(root: Path | None = None) -> dict:
    root = root or ROOT
    cfg = copy.deepcopy(DEFAULTS)
    f = root / "config.toml"
    if f.exists():
        with open(f, "rb") as fh:
            _merge(cfg, tomllib.load(fh))

    data = Path(cfg["paths"]["data_dir"])
    if not data.is_absolute():
        data = root / data
    cfg["paths"]["data_dir"] = data
    cfg["paths"]["allowed_folders"] = [_path(x) for x in cfg["paths"]["allowed_folders"]]
    cfg["knowledge"]["folders"] = [_path(x) for x in cfg["knowledge"].get("folders", [])]
    cfg["paths"]["deny_folders"] = [_path(x) for x in cfg["paths"].get("deny_folders", [])]
    cfg["apps"]["browser_path"] = str(_path(cfg["apps"]["browser_path"])) if cfg["apps"].get("browser_path") else ""
    cfg["folder_aliases"] = {k.lower(): _path(v) for k, v in cfg["folder_aliases"].items()}
    cfg["root"] = root
    for sub in ("logs", "models"):
        (data / sub).mkdir(parents=True, exist_ok=True)
    return cfg
