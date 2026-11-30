"""Everything Odin can actually DO. Phase 1 = safe read / open / note actions only.

Safety rules enforced here (not in the LLM):
  * apps: only Start Menu shortcuts + a short built-in list (appindex.py)
  * folders / files: only inside paths.allowed_folders
  * no shell=True, no user text ever becomes a command line
  * executable-type files are never launched from a file search - their folder is opened instead
  * no delete / move / rename / install / send / pay actions exist
"""
from __future__ import annotations

import ctypes
import difflib
import logging
import os
import re
import subprocess
import time
import webbrowser
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote_plus

from . import calc, fuzzy, web, winctl
from .appindex import AppIndex
from .brain import SITES, Intent
from .lines import say
from .ping import Pinger
from .reminders import Reminders, nice_when
from .feed import Feed
from .tasks import Tasks, morning_report, spoken_summary
from .tiers import ASK_ONCE, FREE, Approvals, tier_of

log = logging.getLogger("odin.actions")

BLOCKED_EXT = {".exe", ".bat", ".cmd", ".ps1", ".vbs", ".vbe", ".js", ".jse", ".msi", ".scr", ".com",
               ".lnk", ".reg", ".hta", ".jar", ".wsf", ".pif", ".cpl", ".dll"}
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "env", "__pycache__", "site-packages", "$recycle.bin", "system volume information", "appdata"}
WALK_SKIP = {"steamapps", "steamlibrary", "epic games", "riot games", "windowsapps", "unity", "unreal engine"}   # huge game / engine trees: not searched for files
DENY_NAMES = {"$recycle.bin", "system volume information", ".ssh", ".aws", ".gnupg"}

SELF_CONFIRMING = {"forget", "close_idle"}   # ask_once actions that put their own question to the owner inside their do_ method

VK = {"vol_up": 0xAF, "vol_down": 0xAE, "mute": 0xAD, "play_pause": 0xB3, "next": 0xB0, "prev": 0xB1}


@dataclass
class Result:
    text: str
    ok: bool = True
    ui: list = field(default_factory=list)  # ("patrol", bool) | ("timer", seconds, label) | ("quit",)
    end: bool = False        # "that is all": do not listen for a follow-up
    followup: bool = True    # False for failures to hear him, so he never loops on silence


def _long_date(d: datetime) -> str:
    day = d.day
    suffix = "th" if 10 <= day % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
    return f"{d:%A}, the {day}{suffix} of {d:%B}"


def human_duration(sec: int) -> str:
    if sec % 3600 == 0 and sec >= 3600:
        n = sec // 3600
        return f"{n} hour" + ("s" if n != 1 else "")
    if sec % 60 == 0 and sec >= 60:
        n = sec // 60
        return f"{n} minute" + ("s" if n != 1 else "")
    return f"{sec} second" + ("s" if sec != 1 else "")


class Actions:
    def __init__(self, cfg: dict, apps: AppIndex):
        self.cfg = cfg
        self.apps = apps
        self.user = cfg["user_name"]
        self.allowed: list[Path] = cfg["paths"]["allowed_folders"]
        self.allow_all: bool = bool(cfg["paths"].get("allow_all_drives", False))
        self.deny: list[Path] = list(cfg["paths"].get("deny_folders", []))
        self.drive_roots: list[Path] = self._fixed_drives() if self.allow_all else []
        self.search_roots: list[Path] = self._make_search_roots()
        self.aliases: dict[str, Path] = cfg["folder_aliases"]
        self.notes = cfg["paths"]["data_dir"] / "notes.md"
        self.last_results: list[Path] = []
        self.brain = None                            # set by the app: answers from text
        self.knowledge = None                        # set by the app: his local library
        self.web_cfg: dict = cfg.get("web", {})
        self.learned_dir: Path = cfg["root"] / "knowledge" / "learned"
        self.last_app: dict | None = None            # the app opened last, for "close it"
        self.pending: dict | None = None             # a "which one?" question waiting for his answer
        self._folder_cache: tuple[float, list] = (0.0, [])
        import threading
        self._idx_lock = threading.Lock()
        self.apps.aliases = {k.lower(): v for k, v in cfg.get("app_aliases", {}).items()}
        # Alfred's duties
        data = cfg["paths"]["data_dir"]
        self.reminders = Reminders(data / "reminders.json")
        self.tasks = Tasks(data, cfg["root"] / "tasks-for-claude.md")
        self.feed = Feed(data)                       # what Claude has told ODIN lately (inbox/update-*.md)
        self.approvals = Approvals()
        self.pinger = Pinger(cfg)
        self.idle_tracker = None                     # set by the app: upkeep.IdleTracker
        self.wellbeing = None                        # set by the app: upkeep.Wellbeing
        self.alert_log: list[tuple[float, str]] = []  # guard alerts, for the morning report
        self.gigdesk = None                          # set by the app: gigdesk.GigDesk (Fiverr / Upwork mail, scam check, drafts)

    # ------------------------------------------------------------ dispatch
    def execute(self, it: Intent) -> Result:
        fn = getattr(self, "do_" + it.action, None)
        if fn is None:
            return Result(it.say or say("unknown_action"), ok=False)
        tier = tier_of(it.action, self.cfg.get("tiers"))
        if tier != FREE and not (tier == ASK_ONCE and it.action in SELF_CONFIRMING):   # everything else that changes things waits for his yes
            return Result(self.approvals.ask(tier, f"You ask for {it.action.replace('_', ' ')}.", lambda: fn(it)), followup=True)
        try:
            res = fn(it)
            if not res.text and it.say:
                res.text = it.say
            return res
        except Exception as e:  # noqa: BLE001
            log.exception("action %s failed", it.action)
            return Result(say("failed", err=type(e).__name__), ok=False)

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _fixed_drives() -> list[Path]:
        """Internal (fixed) drives only: no network shares, USB sticks or optical drives."""
        try:
            import psutil
            return [Path(d.mountpoint) for d in psutil.disk_partitions(all=False) if "fixed" in (d.opts or "").lower()]
        except Exception:  # noqa: BLE001
            return []

    def _make_search_roots(self) -> list[Path]:
        """Where folder names and file searches look: the listed folders, his profile, and every non-system internal drive."""
        roots = list(self.allowed)
        if self.allow_all:
            sysdrive = Path(os.environ.get("SystemDrive", "C:") + "\\").anchor.lower()
            roots.append(Path.home())
            roots += [d for d in self.drive_roots if d.anchor.lower() != sysdrive]
        out: list[Path] = []
        for r in sorted({x.resolve() for x in roots if x.exists()}, key=lambda x: len(x.parts)):
            if not any(o == r or o in r.parents for o in out):     # drop roots already inside another root
                out.append(r)
        return out

    def _denied(self, rp: Path) -> bool:
        if any(rp == d or d in rp.parents for d in self.deny):
            return True
        return any(part.lower() in DENY_NAMES for part in rp.parts)

    def is_allowed(self, p: Path) -> bool:
        try:
            rp = p.resolve()
        except OSError:
            return False
        if self._denied(rp):
            return False
        if any(rp == a or a in rp.parents for a in self.allowed):
            return True
        return self.allow_all and any(rp == r or r in rp.parents for r in self.drive_roots)

    def warm(self) -> None:
        """Build the folder-name index in the background so the first 'open the X folder' is instant."""
        import threading
        threading.Thread(target=self._folder_index, daemon=True).start()
        threading.Thread(target=self.write_inventory, daemon=True, name="inventory").start()

    def write_inventory(self) -> Path | None:
        """Write what is on this PC (programs, drives, top folders) into his library, so he can answer questions about it."""
        try:
            d = self.cfg["root"] / "knowledge" / "system"
            d.mkdir(parents=True, exist_ok=True)
            names = self.apps.names()
            lines = ["# What is installed on this PC", "", f"Scanned {time.strftime('%Y-%m-%d %H:%M')}. {len(names)} programs and apps ODIN can open by name.", ""]
            lines += [f"- {n}" for n in names]
            (d / "apps.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
            out = ["# Drives and folders on this PC", "", f"Scanned {time.strftime('%Y-%m-%d %H:%M')}.", ""]
            for drv in self.drive_roots:
                out.append(f"## Drive {drv.anchor}")
                try:
                    top = sorted((k for k in drv.iterdir() if k.is_dir() and not k.name.startswith((".", "$")) and not self._denied(k)), key=lambda x: x.name.lower())
                except OSError:
                    continue
                for k in top[:300]:
                    out.append(f"- {k.name}")
                    if k.name.lower() in WALK_SKIP or k.name.lower() in SKIP_DIRS:
                        continue
                    try:
                        sub = sorted((s.name for s in k.iterdir() if s.is_dir() and not s.name.startswith(".") and not self._denied(s)), key=str.lower)
                    except OSError:
                        continue
                    if sub:
                        out.append(f"  - inside {k.name}: " + ", ".join(sub[:40]))
                out.append("")
            (d / "folders.md").write_text("\n".join(out) + "\n", encoding="utf-8")
            if self.knowledge is not None:
                self.knowledge.refresh_async()
            log.info("inventory written: %d programs, %d drives", len(names), len(self.drive_roots))
            return d
        except Exception:  # noqa: BLE001
            log.exception("could not write the inventory")
            return None

    def _open_url(self, url: str) -> bool:
        exe = self.apps.browser_exe()
        if exe and os.path.exists(exe):
            if "windowsapps" in exe.lower():
                # A Store app (Dia) opens from its alias but drops the address, so open it, then type the address in.
                subprocess.Popen([exe], close_fds=True)
                if winctl.open_url_in_front_app(url, os.path.basename(exe)):
                    return True
                log.warning("could not type the address into %s; falling back to the plain launch", exe)
            subprocess.Popen([exe, url], close_fds=True)
            return True
        return webbrowser.open(url)

    @staticmethod
    def _key(vk: int, times: int = 1) -> None:
        u = ctypes.windll.user32
        for _ in range(times):
            u.keybd_event(vk, 0, 0, 0)
            u.keybd_event(vk, 0, 2, 0)

    # ------------------------------------------------------------ actions
    def do_chat(self, it: Intent) -> Result:
        return Result(it.say or say("chat_empty"))

    def do_greet(self, it: Intent) -> Result:
        return Result(say("greet", u=self.user))

    def do_time(self, it: Intent) -> Result:
        return Result(say("time", t=datetime.now().strftime("%I:%M %p").lstrip("0")))

    def do_date(self, it: Intent) -> Result:
        return Result(say("date", d=_long_date(datetime.now())))

    def do_system_status(self, it: Intent) -> Result:
        import psutil
        cpu = psutil.cpu_percent(interval=0.5)
        vm = psutil.virtual_memory()
        parts = [f"CPU {cpu:.0f} percent", f"memory {vm.used / 2**30:.0f} of {vm.total / 2**30:.0f} gigabytes"]
        try:
            out = subprocess.run(
                ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=5, creationflags=0x08000000).stdout.strip().split(",")
            util, used, total = (float(x) for x in out)
            parts.append(f"GPU {util:.0f} percent, {used / 1024:.1f} of {total / 1024:.0f} gigabytes video memory")
        except Exception:  # noqa: BLE001
            pass
        b = psutil.sensors_battery()
        if b:
            parts.append(f"battery {b.percent:.0f} percent" + (", charging" if b.power_plugged else ""))
        strained = cpu > 85 or vm.percent > 90
        lead = say("status_strain" if strained else "status_ok") + " "
        return Result(lead + ", ".join(parts) + ".")

    def _launch_app(self, hit: dict) -> Result:
        os.startfile(hit["open"])  # noqa: S606 - target comes from the Start Menu index / built-in list only
        self.last_app = hit
        log.info("open_app -> %s", hit["open"])
        return Result(say("open_app", name=hit["name"]))

    def _ask_which(self, kind: str, opts: list[tuple[str, object]]) -> Result:
        self.pending = {"kind": kind, "opts": opts, "t": time.time()}
        labels = [n for n, _ in opts]
        spoken = ", ".join(labels[:-1]) + " or " + labels[-1]
        return Result(say("which_one", opts=spoken))

    @staticmethod
    def _split_names(name: str) -> list[str]:
        return [p.strip() for p in re.split(r"\s*(?:,|\band\b|\bthen\b|\bplus\b|\balso\b)\s*", name, flags=re.I) if p.strip()]

    def do_open_app(self, it: Intent) -> Result:
        name = (it.args.get("name") or "").strip()
        if not name:
            return Result(say("ask_app"), ok=False)
        kind, val = self.apps.find_ex(name)
        if kind == "hit":
            return self._launch_app(val)
        if kind == "ask":
            return self._ask_which("app", val)
        fk, fv = self._resolve_folder_ex(name)          # he may have meant a folder ("open harbor cafe")
        if fk == "hit" and fv is not None and self.is_allowed(fv):
            os.startfile(str(fv))  # noqa: S606
            return Result(say("open_folder", name=fv.name))
        if fk == "ask":
            return self._ask_which("folder", fv)
        parts = self._split_names(name)                  # "calculator and notes" = two programs
        if len(parts) > 1:
            opened, missing = [], []
            for part in parts:
                hit = self.apps.find(part)
                if hit:
                    os.startfile(hit["open"])  # noqa: S606
                    self.last_app = hit
                    opened.append(hit["name"])
                else:
                    missing.append(part)
            if opened:
                log.info("open_app (several) -> %s", opened)
                text = say("open_apps", names=" and ".join(opened) if len(opened) < 3 else ", ".join(opened[:-1]) + " and " + opened[-1])
                if missing:
                    text += " " + say("no_app", name=" and ".join(missing))
                return Result(text)
        return Result(say("no_app", name=name), ok=False)

    def _close_one(self, name: str, wins: list[dict], mine: set[int]) -> tuple[str, int]:
        """Ask the windows of one app to close -> (label, windows asked). 0 = nothing of it is running."""
        from . import winctl
        names: list[str] = []
        stems: list[str] = []
        label = name
        if not name:
            hit = self.last_app
        else:
            hit = self.apps.find(name)
            names = [name]
        if hit:
            names.append(hit["name"])
            if not name:
                label = hit["name"]
            elif fuzzy.name_score(name, hit["name"]) >= 0.8:
                label = hit["name"]
            if hit.get("target"):
                stems.append(fuzzy.stem(hit["target"]))
        chosen = fuzzy.match_windows(names, wins, stems, mine)
        if not chosen:
            return label, 0
        n = winctl.close_windows([w["hwnd"] for w in chosen])
        log.info("close_app %r -> %d window(s) of %s", label, n, sorted({fuzzy.stem(w["exe"]) for w in chosen}))
        return label, n

    def do_have_app(self, it: Intent) -> Result:
        """'Do I have Netflix?' - checks every program ODIN knows, then folders."""
        name = (it.args.get("name") or "").strip()
        if not name:
            return Result(say("ask_app"), ok=False)
        kind, val = self.apps.find_ex(name)
        if kind == "hit":
            self.last_app = val
            self._offer = (time.time(), val)                 # "open it" within a minute opens this program
            if fuzzy.name_score(name, val["name"]) < 0.85:   # a loose match is not a yes: "photoshop" is not "Photos"
                return Result(say("have_app_near", name=name, near=val["name"], n=len(self.apps.names())), ok=False, followup=True)
            return Result(say("have_app", name=val["name"]), followup=True)
        if kind == "ask":
            return Result(say("have_app_ask", names=" or ".join(label for label, _ in val)), followup=True)
        fk, fv = self._resolve_folder_ex(name)
        if fk == "hit" and fv is not None and self.is_allowed(fv):
            return Result(say("app_is_folder", name=fv.name))
        return Result(say("no_such_app", name=name, n=len(self.apps.names())), ok=False)

    def do_list_apps(self, it: Intent) -> Result:
        names = self.apps.names()
        pre = (it.args.get("prefix") or "").strip().lower()
        if pre:
            sel = [n for n in names if n.lower().startswith(pre)]
            if not sel:
                return Result(say("none_found"), ok=False)
            more = f", and {len(sel) - 12} more" if len(sel) > 12 else ""
            return Result(say("list_apps_filtered", n=len(sel), label=f"start with {pre.upper()}" if len(pre) == 1 else f"start with {pre}", sample=", ".join(sel[:12]) + more))
        sample = ", ".join(names[:8])
        return Result(say("list_apps", n=len(names), sample=sample))

    def do_list_folders(self, it: Intent) -> Result:
        drv = (it.args.get("drive") or "").upper()
        if drv:
            root = next((d for d in self.drive_roots if d.anchor.upper().startswith(drv)), None)
            if root is None:
                return Result(say("none_found"), ok=False)
            try:
                top = sorted((k.name for k in root.iterdir() if k.is_dir() and not k.name.startswith((".", "$")) and not self._denied(k)), key=str.lower)
            except OSError:
                return Result(say("none_found"), ok=False)
            more = f", and {len(top) - 15} more" if len(top) > 15 else ""
            return Result(say("list_folders_one", drive=root.anchor, sample=", ".join(top[:15]) + more))
        return Result(say("list_folders", drives=", ".join(d.anchor for d in self.drive_roots) or "none"))

    def do_close_app(self, it: Intent) -> Result:
        """Ask running apps to close (the same as clicking the X, so they can still ask to save). Never force-kills."""
        from . import winctl
        name = (it.args.get("name") or "").strip()
        if not name and not self.last_app:
            return Result(say("close_which"), ok=False)
        wins, mine = winctl.list_windows(), winctl.own_pids()
        parts = self._split_names(name) if name else [""]
        closed, absent = [], []
        for part in parts:
            label, n = self._close_one(part, wins, mine)
            (closed if n else absent).append(label)
        if not closed:
            return Result(say("not_running", name=" and ".join(absent)), ok=False)
        joined = " and ".join(closed)
        text = say("close_app", name=joined)
        if absent:
            text += " " + say("not_running", name=" and ".join(absent))
        return Result(text)

    def do_math(self, it: Intent) -> Result:
        a = it.args
        r = calc.speak_number(float(a["value"]))
        if not a.get("show"):
            return Result(say("math", r=r))
        from . import winctl
        os.startfile("calc.exe")  # noqa: S606 - fixed built-in
        typed = a.get("typed")
        if not typed:
            return Result(say("math_notyped", r=r))
        ok = False
        try:
            ok = winctl.type_into_calculator(typed)
        except Exception:  # noqa: BLE001
            log.exception("typing into Calculator failed")
        return Result(say("math_typed" if ok else "math_nocalc", r=r))

    def do_convert(self, it: Intent) -> Result:
        a = it.args
        return Result(say("convert", amt=calc.speak_number(float(a["amount"])), src=a["src"], r=calc.speak_number(float(a["value"])), dst=a["dst"]))

    # ------------------------------------------------------------ knowledge: his library and the online world
    @staticmethod
    def _readable(path: str) -> str:
        return re.sub(r"[_\-]+", " ", Path(path).stem).strip()

    def _park(self, q: str) -> str:
        """Write a question he could not answer to <ODIN>/questions-for-claude.md; Claude answers it next session."""
        try:
            f = self.cfg["root"] / "questions-for-claude.md"
            old = f.read_text(encoding="utf-8") if f.exists() else "# Questions for Claude\n\nODIN could not answer these. Answer them in a chat, then save each answer as a note in knowledge/answers and tick the box.\n\n"
            if q.lower() in old.lower():
                return say("noted")
            f.write_text(old + f"- [ ] {time.strftime('%Y-%m-%d')}  {q}\n", encoding="utf-8")
            return say("noted")
        except OSError:
            log.exception("could not park question")
            return ""

    def do_lookup(self, it: Intent) -> Result:
        """Answer a question: his own library first, then the web. Personal questions never leave the PC."""
        q = (it.args.get("query") or "").strip()
        scope = it.args.get("scope", "any")
        if not q:
            return Result(say("ask_lookup"), ok=False)
        if re.search(r"\b(my|mine|our)\b", q.lower()) and scope == "any":
            scope = "local"
        if self.brain is None:
            return Result(say("web_fail"), ok=False)
        if scope in ("any", "local") and self.knowledge is not None:
            hits = self.knowledge.search(q, k=3)
            if hits:
                ctx = "\n\n".join(f"[{i}] {self._readable(h.path)}\n{h.text}" for i, h in enumerate(hits, 1))
                ans = self.brain.answer_from(q, ctx)
                if ans:
                    log.info("lookup %r answered from library (%s)", q, self._readable(hits[0].path))
                    return Result(f"{ans} {say('from_records', name=self._readable(hits[0].path))}")
        if scope == "local":
            return Result(f"{say('not_in_records')} {self._park(q)}".strip(), ok=False)
        if not self.web_cfg.get("enabled", True):
            return Result(f"{say('web_off')} {self._park(q)}".strip(), ok=False)
        srcs = web.gather(q, float(self.web_cfg.get("timeout_s", 7)), int(self.web_cfg.get("sources", 4)))
        if not srcs:
            return Result(f"{say('web_fail')} {self._park(q)}".strip(), ok=False)
        ans = self.brain.answer_from(q, web.as_context(srcs))
        log.info("lookup %r online: %d sources -> %s", q, len(srcs), "answered" if ans else "no answer")
        if not ans:
            return Result(f"{say('web_unknown')} {self._park(q)}".strip(), ok=False)
        if self.web_cfg.get("remember", True) and self.knowledge is not None:
            try:                                           # he keeps what he learned: next time it is answered offline
                body = ans + "\n\n" + "\n\n".join(s.text[:500] for s in srcs[:2])
                self.knowledge.save_learned(self.learned_dir, q, body, [s.url for s in srcs])
                self.knowledge.refresh_async()
            except OSError:
                log.exception("could not save what was learned")
        return Result(ans)

    def do_study(self, it: Intent) -> Result:
        """Research a topic online, write study notes into his library, and remember them offline."""
        q = (it.args.get("query") or "").strip()
        if not q:
            return Result(say("ask_lookup"), ok=False)
        if not self.web_cfg.get("enabled", True):
            return Result(say("web_off"), ok=False)
        srcs = web.gather(q, float(self.web_cfg.get("timeout_s", 7)) + 3, int(self.web_cfg.get("sources", 4)), deep=True)
        if not srcs or self.brain is None:
            return Result(say("web_fail"), ok=False)
        notes = self.brain.notes_from(q, web.as_context(srcs, 6000))
        if not notes:
            return Result(say("web_unknown"), ok=False)
        self.knowledge.save_learned(self.learned_dir, q, notes, [s.url for s in srcs])
        self.knowledge.refresh_async()
        log.info("study %r -> %d note lines from %d sources", q, notes.count("\n") + 1, len(srcs))
        return Result(say("studied", topic=q, n=notes.count("\n") + 1))

    def _learn_folder(self, p: Path) -> Result:
        if not self.is_allowed(p) or not p.is_dir():
            return Result(say("folder_forbidden"), ok=False)
        new = self.knowledge.add_folder(p)
        self.knowledge.refresh_async()
        return Result(say("learn_folder" if new else "learn_folder_known", name=p.name))

    def do_learn_folder(self, it: Intent) -> Result:
        name = (it.args.get("name") or "").strip()
        if self.knowledge is None:
            return Result(say("web_fail"), ok=False)
        kind, val = self._resolve_folder_ex(name)
        if kind == "ask":
            return self._ask_which("learn", val)
        if kind != "hit" or val is None:
            return Result(say("no_folder", name=name), ok=False)
        return self._learn_folder(Path(val))

    def do_help(self, it: Intent) -> Result:
        return Result(say("capabilities"))

    def do_end_chat(self, it: Intent) -> Result:
        return Result(say("end_chat"), end=True)

    def try_pending(self, text: str) -> Result | None:
        """If he was just asked "which one?", read his answer. None = it was not an answer (treat as a new command)."""
        p, self.pending = self.pending, None
        if not p or time.time() - p["t"] > 90:
            return None
        t = " ".join(text.lower().strip(" .!?,").split())
        for _ in range(2):
            t = re.sub(r"^(?:open|choose|select|pick|go with|i mean|i meant|the)\s+", "", t)
        if re.fullmatch(r"(neither|none|none of them|cancel|never ?mind|forget it|no|nope)", t):
            return Result(say("pick_dropped"), end=True)
        opts = p["opts"]
        ordinals = {"first": 0, "1": 0, "one": 0, "second": 1, "2": 1, "two": 1, "third": 2, "3": 2, "three": 2, "last": len(opts) - 1}
        idx = None
        m = re.fullmatch(r"(?:the |number |option |no\.? )?(first|second|third|last|1|2|3|one|two|three)(?: one)?", t)
        if m and ordinals[m.group(1)] < len(opts):
            idx = ordinals[m.group(1)]
        else:
            ranked = fuzzy.rank(t, [(n, i) for i, (n, _) in enumerate(opts)])
            if ranked and ranked[0][0] >= 0.8 and (len(ranked) == 1 or ranked[0][0] - ranked[1][0] >= 0.05):
                idx = ranked[0][2]
        if idx is None:
            return None
        target = opts[idx][1]
        if p["kind"] == "app":
            return self._launch_app(target)
        if p["kind"] == "learn":
            return self._learn_folder(Path(target))
        if not self.is_allowed(Path(target)):
            return Result(say("folder_forbidden"), ok=False)
        os.startfile(str(target))  # noqa: S606
        return Result(say("open_folder", name=Path(target).name))

    def do_open_site(self, it: Intent) -> Result:
        name = it.args.get("name", "")
        url = SITES.get(name)
        if not url:
            return Result(say("no_site"), ok=False)
        self._open_url(url)
        return Result(say("open_site", name=name))

    def do_web_search(self, it: Intent) -> Result:
        q = (it.args.get("query") or "").strip()
        if not q:
            return Result(say("ask_search"), ok=False)
        self._open_url("https://www.google.com/search?q=" + quote_plus(q))
        return Result(say("search", q=q))

    def _folder_index(self) -> list[tuple[str, Path]]:
        """Folders (7 levels deep, shallowest first) in every search root. An old index is used at once while a new
        one is built in the background, so he never makes the owner wait for a rescan."""
        ts, cached = self._folder_cache
        if cached:
            if time.time() - ts > 300 and self._idx_lock.acquire(blocking=False):
                import threading

                def refresh():
                    try:
                        self._build_folder_index()
                    finally:
                        self._idx_lock.release()
                threading.Thread(target=refresh, daemon=True).start()
            return cached
        with self._idx_lock:                              # first time (or the startup scan is still running): wait for it
            ts, cached = self._folder_cache
            return cached or self._build_folder_index()

    def _build_folder_index(self) -> list[tuple[str, Path]]:
        from collections import deque
        out: list[tuple[str, Path]] = []
        t0 = time.time()
        q = deque((r, 0) for r in self.search_roots)
        while q and len(out) < 40000 and time.time() - t0 < 9:
            d, depth = q.popleft()
            try:
                kids = [k for k in d.iterdir() if k.is_dir() and not k.name.startswith(".") and k.name.lower() not in SKIP_DIRS]
            except OSError:
                continue
            for k in kids:
                if self.deny and self._denied(k):
                    continue
                out.append((k.name, k))
                if depth < 6 and k.name.lower() not in WALK_SKIP:
                    q.append((k, depth + 1))
        self._folder_cache = (time.time(), out)
        return out

    def _resolve_folder_ex(self, name: str):
        """-> ("hit", Path) | ("ask", [(label, Path), ...]) | ("none", None). Loose: partial names, any word order."""
        raw = name.strip().strip("\"'")
        n = raw.lower()
        if n in self.aliases:
            return "hit", self.aliases[n]
        if os.path.isabs(raw) and self.is_allowed(Path(raw)):
            return "hit", Path(raw)
        q = " ".join(fuzzy.qtokens(raw))
        if q in self.aliases:
            return "hit", self.aliases[q]
        items = self._folder_index()
        ranked = fuzzy.rank(raw, [(nm, p) for nm, p in items])
        kind, val = fuzzy.decide(ranked)
        if kind == "ask":                                   # same-named folders in different places: say where
            seen: dict[str, int] = {}
            for nm, _ in val:
                seen[nm.lower()] = seen.get(nm.lower(), 0) + 1
            val = [((f"{nm} in {p.parent.name}" if seen[nm.lower()] > 1 else nm), p) for nm, p in val]
        return kind, val

    def _resolve_folder(self, name: str) -> Path | None:
        kind, val = self._resolve_folder_ex(name)
        return val if kind == "hit" else None

    def do_open_folder(self, it: Intent) -> Result:
        name = (it.args.get("name") or "").strip()
        kind, val = self._resolve_folder_ex(name)
        if kind == "ask":
            return self._ask_which("folder", val)
        p = val if kind == "hit" else None
        if not p or not p.exists():
            return Result(say("no_folder", name=name), ok=False)
        if not self.is_allowed(p):
            return Result(say("folder_forbidden"), ok=False)
        os.startfile(str(p))  # noqa: S606
        return Result(say("open_folder", name=p.name))

    def do_find_files(self, it: Intent) -> Result:
        q = (it.args.get("query") or "").strip().lower()
        tokens = [t for t in q.replace("_", " ").replace("-", " ").split() if t]
        if not tokens:
            return Result(say("ask_file"), ok=False)
        hits: list[tuple[float, Path]] = []
        seen = 0
        t0 = time.time()
        for root in self.search_roots:
            base_depth = len(root.parts)
            for dp, dn, fn in os.walk(root):
                dn[:] = [d for d in dn if d.lower() not in SKIP_DIRS and not d.startswith(".") and d.lower() not in WALK_SKIP and not self._denied(Path(dp) / d)]
                if len(Path(dp).parts) - base_depth >= 5:
                    dn[:] = []
                for f in fn:
                    seen += 1
                    fl = f.lower().replace("_", " ").replace("-", " ")
                    if all(t in fl for t in tokens):
                        p = Path(dp) / f
                        try:
                            hits.append((p.stat().st_mtime, p))
                        except OSError:
                            pass
                if seen > 250000 or time.time() - t0 > 10:
                    break
            if seen > 250000 or time.time() - t0 > 10:
                break
        hits.sort(reverse=True)
        self.last_results = [p for _, p in hits[:5]]
        if not hits:
            return Result(say("no_files", q=q), ok=False)
        top = self.last_results[0]
        n = len(hits)
        return Result(say("found_files", n=n, noun="file" if n == 1 else "files", top=top.name, where=top.parent.name))

    def do_open_last(self, it: Intent) -> Result:
        offer = getattr(self, "_offer", None)
        if offer and time.time() - offer[0] < 60:
            self._offer = None
            return self._launch_app(offer[1])
        if not self.last_results:
            return Result(say("no_found_yet"), ok=False)
        p = self.last_results[0]
        if not self.is_allowed(p) or not p.exists():
            return Result(say("cannot_open"), ok=False)
        if p.suffix.lower() in BLOCKED_EXT:
            subprocess.Popen(["explorer.exe", "/select,", str(p)])
            return Result(say("program_file", name=p.name))
        os.startfile(str(p))  # noqa: S606
        return Result(say("open_folder", name=p.name))

    def do_note(self, it: Intent) -> Result:
        text = " ".join((it.args.get("text") or "").split())  # one line, no injected newlines
        if not text:
            return Result(say("ask_note"), ok=False)
        with open(self.notes, "a", encoding="utf-8") as f:
            f.write(f"- {datetime.now():%Y-%m-%d %H:%M}  {text}\n")
        return Result(say("note_done"))

    def do_read_notes(self, it: Intent) -> Result:
        if not self.notes.exists():
            return Result(say("no_notes"))
        lines = [ln.strip("- \n") for ln in self.notes.read_text(encoding="utf-8").splitlines() if ln.strip()][-3:]
        lines = [ln[17:].strip() if len(ln) > 17 and ln[4] == "-" else ln for ln in lines]
        return Result(say("notes_lead") + ". ".join(lines) + "." if lines else say("no_notes"))

    def do_timer(self, it: Intent) -> Result:
        secs = int(it.args.get("seconds") or 0)
        if secs <= 0 or secs > 24 * 3600:
            return Result(say("timer_bad"), ok=False)
        label = (it.args.get("label") or "").strip()
        msg = say("timer_set_label" if label else "timer_set", dur=human_duration(secs))
        return Result(msg, ui=[("timer", secs, label)])

    def do_volume(self, it: Intent) -> Result:
        d = it.args.get("direction")
        if d == "up":
            self._key(VK["vol_up"], 5)
            return Result(say("volume_up"))
        if d == "down":
            self._key(VK["vol_down"], 5)
            return Result(say("volume_down"))
        self._key(VK["mute"])
        return Result(say("mute"))

    def do_media(self, it: Intent) -> Result:
        k = it.args.get("key", "play_pause")
        self._key(VK[k])
        return Result(say({"play_pause": "media_play", "next": "media_next", "prev": "media_prev"}[k]))

    def do_patrol(self, it: Intent) -> Result:
        on = bool(it.args.get("on"))
        return Result(say("watch_on" if on else "watch_off"), ui=[("patrol", on)])

    def do_quit(self, it: Intent) -> Result:
        return Result(say("farewell", u=self.user), ui=[("quit",)])


    # ------------------------------------------------------------ Alfred's duties
    def try_approval(self, text: str) -> Result | None:
        """If ODIN just asked the owner to confirm something, read his answer. None = nothing was pending, or it was a new command."""
        r = self.approvals.answer(text)
        if r is None:
            return None
        spoken, res = r
        if res is None:
            return Result(spoken or say("approval_cancelled"), end=not self.approvals.pending())
        return res

    def _add_when(self, kind: str, it: Intent) -> Result:
        text = " ".join((it.args.get("text") or "").split())
        when_s = it.args.get("when") or ""
        if not text:
            return Result(say("remind_what"), ok=False)
        if not when_s:
            return Result(say("remind_when"), ok=False)
        when = datetime.fromisoformat(when_s)
        now = datetime.now()
        if when <= now:
            return Result(say("remind_past"), ok=False)
        self.reminders.add(text, when, kind)
        return Result(say("deadline_set" if kind == "deadline" else "remind_set", what=text, when=nice_when(when, now)))

    def do_remind(self, it: Intent) -> Result:
        return self._add_when("reminder", it)

    def do_deadline(self, it: Intent) -> Result:
        return self._add_when("deadline", it)

    def do_list_reminders(self, it: Intent) -> Result:
        items = self.reminders.open_items()
        if not items:
            return Result(say("no_reminders"))
        said = "; ".join(self.reminders.describe(r) for r in items[:4])
        if len(items) > 4:
            said += f"; and {len(items) - 4} more"
        return Result(say("reminders_lead", items=said))

    def do_snooze(self, it: Intent) -> Result:
        secs = int(it.args.get("seconds") or 600)
        if not self.reminders.snooze(secs):
            return Result(say("nothing_to_snooze"), ok=False)
        return Result(say("snoozed", dur=human_duration(secs)))

    last_kind = "reminder"        # what ODIN spoke of last, set by the app: "reminder" or "task"

    def do_done(self, it: Intent) -> Result:
        rid = int(it.args.get("id") or 0)
        if rid:
            if any(r["id"] == rid for r in self.tasks.items()) and self.tasks.resolve(rid):
                return Result(say("marked_done"))
            if any(r["id"] == rid for r in self.reminders.open_items()):
                self.reminders.done(rid)
                return Result(say("marked_done"))
            return Result(say("nothing_done"), ok=False)
        order = ["task", "reminder"] if self.last_kind == "task" else ["reminder", "task"]
        for kind in order:
            if kind == "reminder":
                if self.reminders.last_id and any(r["id"] == self.reminders.last_id for r in self.reminders.open_items()):
                    self.reminders.done()
                    return Result(say("marked_done"))
            else:
                nw = self.tasks.needs_owner()
                if nw:
                    self.tasks.resolve(max(nw, key=lambda r: r["created"])["id"], "handled by the owner")
                    return Result(say("marked_done"))
        return Result(say("nothing_done"), ok=False)

    def do_delegate(self, it: Intent) -> Result:
        text = " ".join((it.args.get("text") or "").split())
        if not text:
            return Result(say("delegate_what"), ok=False)
        rec = self.tasks.add(text)
        return Result(say("delegated", n=rec["id"]))

    def do_list_tasks(self, it: Intent) -> Result:
        if it.args.get("who") == "owner":
            nw = self.tasks.needs_owner()
            if not nw:
                return Result(say("owner_none"))
            self.tasks.ack_all_owner()                    # he has now been told: stop the pings
            return Result(say("owner_list", items="; ".join(f"number {r['id']}, {r['title']}" for r in nw[:4])))
        mine = self.tasks.for_claude()
        if not mine:
            return Result(say("claude_none"))
        return Result(say("claude_list", n=len(mine), items="; ".join(r["title"] for r in mine[:4])))

    def do_morning_report(self, it: Intent) -> Result:
        deadlines = [self.reminders.describe(r) for r in self.reminders.open_items()]
        horizon = time.time() - 24 * 3600
        alerts = [a for ts, a in self.alert_log if ts >= horizon]
        idle: list[str] = []
        try:
            lf = self.cfg["paths"]["data_dir"] / "logs" / "idle-closer.log"
            if lf.exists():
                idle = [ln.strip() for ln in lf.read_text(encoding="utf-8").splitlines()[-40:] if "WOULD CLOSE" in ln or "CLOSED" in ln][-8:]
        except OSError:
            pass
        text = morning_report(self.tasks, deadlines, alerts, idle)
        try:
            d = self.cfg["paths"]["data_dir"] / "reports"
            d.mkdir(exist_ok=True)
            (d / f"morning-{datetime.now():%Y-%m-%d}.md").write_text(text, encoding="utf-8")
        except OSError:
            log.exception("could not write the morning report")
        return Result(say("report_written", summary=spoken_summary(self.tasks, len(deadlines), len(alerts), self.user)))

    _STOP = {"the", "a", "an", "my", "note", "notes", "about", "on", "of", "that", "this"}

    def _forget_hits(self, words: list[str]) -> tuple[list[str], list[int]]:
        lines = self.notes.read_text(encoding="utf-8").splitlines() if self.notes.exists() else []
        return lines, [i for i, ln in enumerate(lines) if all(w in ln.lower() for w in words)]

    def do_forget(self, it: Intent) -> Result:
        """Strike matching lines from his notes. Asks first, and keeps a dated copy of the notes."""
        words = [w for w in re.findall(r"[a-z0-9]+", (it.args.get("query") or "").lower()) if w not in self._STOP]
        if not words:
            return Result(say("forget_what"), ok=False)
        _, hit = self._forget_hits(words)
        if not hit:
            return Result(say("forget_none"), ok=False)
        n = len(hit)

        def run() -> Result:
            lines, hit_now = self._forget_hits(words)                 # read again: a note may have been added meanwhile
            if not hit_now:
                return Result(say("forget_none"), ok=False)
            bak = self.notes.with_name(f"notes.bak-{datetime.now():%Y%m%d-%H%M%S}.md")
            bak.write_text("\n".join(lines) + "\n", encoding="utf-8")
            gone = set(hit_now)
            keep = [ln for i, ln in enumerate(lines) if i not in gone]
            self.notes.write_text("\n".join(keep) + ("\n" if keep else ""), encoding="utf-8")
            if self.knowledge:
                self.knowledge.refresh_async()
            return Result(say("forgot", n=len(gone), s="" if len(gone) == 1 else "s"))

        return Result(self.approvals.ask(ASK_ONCE, say("forget_ask", n=n, s="" if n == 1 else "s", q=" ".join(words)), run))

    def do_close_idle(self, it: Intent) -> Result:
        t = self.idle_tracker
        cands = t.candidates() if t else []
        if not cands:
            return Result(say("idle_nothing"))
        names = ", ".join(c["name"] for c in cands[:3])

        def run() -> Result:
            done = []
            for c in t.candidates()[: t.max_per_sweep]:
                winctl.close_windows(c["hwnds"])                      # polite WM_CLOSE: an app with unsaved work asks him to save
                t.idle[c["exe"]] = 0.0
                done.append(c["name"])
            return Result(say("idle_closed", names=", ".join(done)) if done else say("idle_nothing"))

        return Result(self.approvals.ask(ASK_ONCE, say("idle_ask", names=names), run))

    def do_upkeep_status(self, it: Intent) -> Result:
        rank = self.idle_tracker.ranking(5) if self.idle_tracker else []
        if not rank:
            return Result(say("idle_none"))
        mode = self.cfg.get("upkeep", {}).get("idle_closer", "log")
        return Result(say("idle_list", items=", ".join(f"{n} {h:.1f} hours" for n, h in rank), mode="close" if mode == "close" else "log only, nothing is closed"))

    def do_wellbeing(self, it: Intent) -> Result:
        wb = self.wellbeing
        if wb is None:
            return Result(say("failed", err="Wellbeing"), ok=False)
        mode = it.args.get("mode")
        if mode == "off":
            wb.enabled = False
            return Result(say("wb_off"))
        if mode == "on":
            wb.enabled, wb.snooze_until = True, 0.0
            return Result(say("wb_on"))
        minutes = int(it.args.get("minutes") or 0)
        if it.args.get("today") or not minutes:
            now = datetime.now()
            minutes = int(((now.replace(hour=23, minute=59, second=0, microsecond=0) - now).total_seconds() // 60) + 1) if it.args.get("today") else 120
        wb.snooze(minutes)
        return Result(say("wb_snoozed", dur=human_duration(minutes * 60)))

    # ------------------------------------------------------------ the gig desk (read-only: ODIN drafts, boss sends)
    def _gig_items(self, items: list[dict], n: int = 4) -> str:
        return "; ".join(self.gigdesk.short(i) for i in items[:n])

    def do_gigs(self, it: Intent) -> Result:
        gd = self.gigdesk
        if gd is None or (not gd.enabled and not gd.dead):
            return Result(say("gigs_off", u=self.user), ok=False)
        checked = it.args.get("mode") == "check"
        if checked and gd.enabled:
            gd.poll()
            gd.take_untold()                             # he is being told now, so the arrival alert would only repeat it
        if gd.dead:
            return Result(say("gigs_stopped", why=gd.dead, u=self.user), ok=False)
        pend = gd.pending()
        if not pend:
            return Result(say("gigs_checked_none" if checked else "gigs_none", u=self.user))
        return Result(say("gigs_checked" if checked else "gigs_list", n=len(pend), items=self._gig_items(pend), u=self.user))

    def do_gig_draft(self, it: Intent) -> Result:
        gd = self.gigdesk
        if gd is None:
            return Result(say("gigs_off", u=self.user), ok=False)
        n = int(it.args.get("id") or 0)
        item = gd.ensure_draft(n)
        if item is None:
            return Result(say("gig_unknown" if n else "gig_nothing", u=self.user), ok=False)
        if item["verdict"] == "scam":
            return Result(say("gig_scam", n=item["id"], flags="; ".join(item["flags"]) or "it is not what it claims"), ok=False)
        if not item.get("draft"):
            return Result(say("gig_no_draft", n=item["id"], u=self.user), ok=False)
        return Result(say("gig_draft", n=item["id"], draft=item["draft"], u=self.user))

    def do_gig_done(self, it: Intent) -> Result:
        gd = self.gigdesk
        n = int(it.args.get("id") or 0)
        if gd is None or not n or not gd.set_status(n, "done"):
            return Result(say("gig_unknown", u=self.user), ok=False)
        return Result(say("gig_done", n=n, what=it.args.get("what") or "dismissed"))

    def _recent_errors(self, hours: int = 12) -> tuple[int, str, str]:
        """ERROR lines in ODIN's own log over the last hours -> (count, time of the first, the last one)."""
        lf = self.cfg["paths"]["data_dir"] / "logs" / "odin.log"
        try:
            size = lf.stat().st_size
            with open(lf, "rb") as fh:
                fh.seek(max(0, size - 400_000))
                lines = fh.read().decode("utf-8", "replace").splitlines()
        except OSError:
            return 0, "", ""
        horizon = datetime.now() - timedelta(hours=hours)
        hits = []
        for ln in lines:
            m = re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d+ (?:ERROR|CRITICAL) (\S+?): (.*)$", ln)
            if not m:
                continue
            try:
                ts = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
            except ValueError:
                continue
            if ts >= horizon:
                hits.append((ts, m.group(2).replace("odin.", ""), m.group(3)))
        if not hits:
            return 0, "", ""
        return len(hits), hits[0][0].strftime("%I:%M %p").lstrip("0"), f"{hits[-1][1]}, {hits[-1][2][:80]}"

    def do_briefing(self, it: Intent) -> Result:
        """Schedule, gigs, what needs the owner, errors: the one answer to 'update'."""
        parts: list[str] = []
        due = [self.reminders.describe(r) for r in self.reminders.open_items()][:3]
        parts.append(say("briefing_schedule", items="; ".join(due)) if due else say("briefing_schedule_none"))
        gd = self.gigdesk
        if gd is None or not gd.enabled:
            pend = []
            parts.append("The gig desk is not connected to your email yet.")
        else:
            pend = gd.pending()
            parts.append(say("briefing_gigs", n=len(pend), items=self._gig_items(pend, 3)) if pend else say("briefing_gigs_none"))
        nw = self.tasks.needs_owner()
        parts.append(say("briefing_needs", n=len(nw), items="; ".join(r["title"] for r in nw[:3])) if nw else say("briefing_needs_none"))
        n_err, since, last = self._recent_errors()
        parts.append(say("briefing_errors", n=n_err, since=since, last=last) if n_err else say("briefing_errors_none"))
        mine = self.tasks.for_claude()
        news = self.feed.recent(1, max_age_h=36)
        if news:
            parts.append(f"Latest from Claude: {news[0]['title']}.")
        parts.append(f"{len(mine)} task{'s' if len(mine) != 1 else ''} wait for Claude." if mine else "Nothing waits for Claude.")
        return Result(say("briefing", u=self.user, parts=" ".join(parts)))

    def do_health(self, it: Intent) -> Result:
        """'Is it working?': what is connected and what is not, in plain words."""
        parts: list[str] = []
        gd = self.gigdesk
        if gd is None or not gd.enabled_cfg:
            parts.append("Gmail is not connected. The gig desk is off.")
        elif gd.dead:
            parts.append(f"Gmail refused the login. {gd.dead}. Run the Gmail setup again.")
        elif not gd.enabled:
            parts.append("Gmail is switched on but the app password is missing. Run the Gmail setup.")
        elif gd.last_ok:
            mins = max(0, int((time.time() - gd.last_ok) / 60))
            n = len(gd.pending())
            parts.append(f"Gmail is connected. The last mail check was {mins} minute{'s' if mins != 1 else ''} ago and worked. "
                         + (f"{n} gig message{'s' if n != 1 else ''} wait." if n else "No gig messages wait."))
        elif gd.last_err:
            parts.append(f"Gmail is set up but the last check failed ({gd.last_err}). I will keep trying.")
        else:
            parts.append("Gmail is set up. The first mail check has not run yet; it runs within five minutes.")
        try:
            parts.append(self.brain.status())
        except Exception:  # noqa: BLE001
            pass
        n_err, since, last = self._recent_errors()
        parts.append(f"{n_err} errors in my log since {since}. The last: {last}." if n_err else "No errors in my log.")
        nw, mine = len(self.tasks.needs_owner()), len(self.tasks.for_claude())
        parts.append(f"{nw} thing{'s' if nw != 1 else ''} need{'' if nw != 1 else 's'} you and {mine} wait{'' if mine != 1 else 's'} for Claude." if (nw or mine) else "Nothing is waiting.")
        return Result(f"{self.user}. " + " ".join(parts))

    def do_claude_updates(self, it: Intent) -> Result:
        """What Claude has reported lately (the feed also lands in #claude-tasks)."""
        recent = self.feed.recent(4)
        if not recent:
            return Result(f"{self.user}. Claude has sent me nothing yet.")
        lines = []
        for r in recent:
            when = datetime.fromtimestamp(r["t"]).strftime("%d %b %H:%M")
            lines.append(f"{when}: {r['title']}" + (f" - {r['body'][:200]}" if r["body"] else ""))
        return Result(f"{self.user}. Latest from Claude. " + " | ".join(lines))

    def do_ping_test(self, it: Intent) -> Result:
        if not self.pinger.enabled:
            return Result(say("ping_off"), ok=False)
        ok, why = self.pinger.send("ODIN test", "If you can read this, the ping works.", urgent=True)
        return Result(say("ping_sent") if ok else say("ping_not_sent", why=why), ok=ok)
