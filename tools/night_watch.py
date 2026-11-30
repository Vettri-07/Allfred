"""Night watch: run each watched program's check while the owner is away and hand problems to ODIN's task queue.

   python tools/night_watch.py            run every watch in E:\\ODIN\\night-watch.toml once
   python tools/night_watch.py --list     show what is watched

E:\\ODIN\\night-watch.toml (the owner writes it; the commands are never taken from speech or from any file ODIN reads):

   [[watch]]
   name = "ODIN tests"
   cwd = "E:/ODIN"
   command = ["E:/ODIN/.venv/Scripts/python.exe", "tests/test_router.py"]   # a list: never run through a shell
   timeout_s = 600

What it does with a result:
   passes            -> logs it, and ticks off an earlier failure task for the same watch ("now passing").
   fails             -> queues ONE task for Claude with the tail of the output (a repeat failure is not queued twice).
   fails, and the output smells like a human step (login, code, captcha, permission, 2FA)
                     -> escalates to NEEDS OWNER: spoken, phone ping after 10 minutes, UNRESOLVED in the morning report after 30.
It only reads and reports. It never edits code or fixes anything by itself.
It is NOT scheduled until the owner says so (Task Scheduler entry), so it runs only when asked.
"""
from __future__ import annotations

import re
import subprocess
import sys
import tomllib
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from odin import config  # noqa: E402
from odin.tasks import Tasks  # noqa: E402

HUMAN = re.compile(r"\b(log ?in|sign ?in|password|passcode|captcha|verification code|verify|2fa|two[- ]factor|otp|sms code|"
                   r"permission denied|access is denied|unauthori[sz]ed|authentication|consent|licen[cs]e (?:expired|required))\b", re.I)


def load_watches(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, "rb") as f:
        data = tomllib.load(f)
    out = []
    for w in data.get("watch", []):
        cmd = w.get("command")
        if not (w.get("name") and isinstance(cmd, list) and cmd and all(isinstance(x, str) for x in cmd)):
            print(f"skipped a watch with no name or a non-list command: {w.get('name')!r}")
            continue
        out.append({"name": w["name"], "cwd": w.get("cwd") or None, "command": cmd, "timeout_s": int(w.get("timeout_s", 600))})
    return out


def run_watch(w: dict, tasks: Tasks, runner=subprocess.run) -> str:
    """-> 'pass' | 'fail' | 'human' | 'timeout'. Queues tasks as needed."""
    title_fail = f"Night watch: {w['name']} is failing"
    title_human = f"Night watch: {w['name']} needs a human check"
    try:
        r = runner(w["command"], cwd=w["cwd"], capture_output=True, text=True, timeout=w["timeout_s"], errors="replace",
                   creationflags=0x08000000 if sys.platform == "win32" else 0)
        rc, out = r.returncode, (r.stdout or "") + "\n" + (r.stderr or "")
    except subprocess.TimeoutExpired:
        rc, out = -1, f"The check did not finish within {w['timeout_s']} seconds."
    except OSError as e:
        rc, out = -2, f"Could not start the check: {e}"
    open_titles = {t["title"]: t for t in tasks.items() if t["status"] in ("open", "needs_owner")}
    if rc == 0:
        for t in (title_fail, title_human):
            if t in open_titles:
                tasks.resolve(open_titles[t]["id"], "now passing")
        return "pass"
    tail = " | ".join(ln.strip() for ln in out.strip().splitlines()[-12:] if ln.strip())[-500:]
    detail = f"exit {rc}. {tail}"
    if HUMAN.search(out):
        if title_human not in open_titles:
            tasks.escalate(title_human, detail)
        return "human"
    if title_fail not in open_titles:
        tasks.add(title_fail, detail)
    return "timeout" if rc == -1 else "fail"


def main(argv: list[str]) -> int:
    cfg = config.load()
    ws = load_watches(cfg["root"] / "night-watch.toml")
    if "--list" in argv:
        print("\n".join(f"{w['name']}: {' '.join(w['command'])}" for w in ws) or "nothing is watched (no night-watch.toml)")
        return 0
    if not ws:
        print("nothing is watched: E:\\ODIN\\night-watch.toml does not exist or has no [[watch]] entries")
        return 0
    ts = Tasks(cfg["paths"]["data_dir"], cfg["root"] / "tasks-for-claude.md")
    log = cfg["paths"]["data_dir"] / "logs" / "night-watch.log"
    code = 0
    for w in ws:
        res = run_watch(w, ts)
        line = f"{datetime.now():%Y-%m-%d %H:%M}  {res.upper():7} {w['name']}"
        print(line)
        with open(log, "a", encoding="utf-8") as f:
            f.write(line + "\n")
        code |= 0 if res == "pass" else 1
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
