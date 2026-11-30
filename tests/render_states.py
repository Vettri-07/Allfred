"""Render every companion state to PNG (offscreen) so the look can be checked without a display.
Usage:  QT_QPA_PLATFORM=offscreen python tests/render_states.py <out_dir>"""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from odin.ui import ACCENT, IRIS, Companion  # noqa: E402

out = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
out.mkdir(parents=True, exist_ok=True)
app = QApplication([])
c = Companion(scale=1.0, patrol=False)
c.start()
c.timer.stop()

frames = []
for state in ("idle", "listening", "thinking", "speaking", "happy", "error", "sleep"):
    c.set_state(state)
    c.temp_state = ("", 0)
    c.color = QColor(ACCENT[state])
    c.iris = QColor(IRIS[state])
    c.open = {'sleep': 0.07, 'happy': 0.62}.get(state, 1.0)
    c.gx = 0.5 if state == 'idle' else 0.0
    c.level = 0.7 if state == "listening" else 0.0
    c.t = 1.37
    c.bubble_text = {"idle": "ODIN awakens. The realm is clear.", "listening": "Listening…",
                     "speaking": "The hour is 11:42 AM. Mind it."}.get(state, "")
    c.bubble_alpha = 1.0 if c.bubble_text else 0.0
    c._layout_bubble()
    c._apply_geometry()
    w, h = c.width(), c.height()
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(QColor("#7d8590"))  # grey stand-in for a desktop
    c.render(img)
    frames.append(img)

# contact sheet
sw = sum(f.width() for f in frames) + 10 * (len(frames) + 1)
sh = max(f.height() for f in frames) + 20
sheet = QImage(sw, sh, QImage.Format_ARGB32)
sheet.fill(QColor("#7d8590"))
p = QPainter(sheet)
x = 10
for f in frames:
    p.drawImage(x, sh - f.height() - 10, f)
    x += f.width() + 10
p.end()
sheet.save(str(out / "companion_states.png"))
print("saved", out / "companion_states.png", sheet.width(), "x", sheet.height())
