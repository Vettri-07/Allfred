"""Claude's way to tell ODIN (and so the owner's Discord) something. Writes inbox/update-<kind>-<time>.md; ODIN posts it within a minute.

  python tools/claude_update.py "Title" "details..."            # to #claude-tasks
  python tools/claude_update.py --kind needs "Title" "details"   # to #needs-owner
kinds: claude, needs, report, guard, night, reminder
"""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main(argv: list[str]) -> int:
    kind = "claude"
    if len(argv) >= 2 and argv[0] == "--kind":
        kind, argv = argv[1], argv[2:]
    if not argv:
        print(__doc__)
        return 2
    title, body = argv[0], " ".join(argv[1:])
    inbox = ROOT / "inbox"
    inbox.mkdir(exist_ok=True)
    path = inbox / f"update-{kind}-{int(time.time())}.md"
    path.write_text(f"{title}\n{body}\n", encoding="utf-8")
    print("queued:", path.name)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
