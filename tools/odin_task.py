"""Add to or tick off ODIN's task queue from a script, the night watch, or Claude.

  python tools/odin_task.py add "Fix the cafe drawing script" "AC-FX-01 fails on layer names"   # a job for Claude
  python tools/odin_task.py escalate "Login test needs a code" "the site asks for an SMS code"   # needs the owner: spoken, phone ping after 10 min, UNRESOLVED after 30
  python tools/odin_task.py done 3 "fixed: layer names were upper case"
  python tools/odin_task.py list

ODIN (if running) picks changes up within a minute. The queue is also written to <ODIN>/tasks-for-claude.md.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from odin import config  # noqa: E402
from odin.tasks import Tasks  # noqa: E402


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in ("add", "escalate", "done", "list"):
        print(__doc__)
        return 2
    cfg = config.load()
    ts = Tasks(cfg["paths"]["data_dir"], cfg["root"] / "tasks-for-claude.md")
    cmd, args = argv[0], argv[1:]
    if cmd == "list":
        print(ts.to_markdown())
        return 0
    if cmd == "done":
        if not args or not args[0].isdigit():
            print("usage: done <id> [note]")
            return 2
        r = ts.resolve(int(args[0]), " ".join(args[1:]))
        print("ticked off" if r else "no such task")
        return 0 if r else 1
    if not args:
        print(f"usage: {cmd} <title> [detail]")
        return 2
    rec = (ts.add if cmd == "add" else ts.escalate)(args[0], " ".join(args[1:]))
    print(f"#{rec['id']} {cmd}: {rec['title']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
