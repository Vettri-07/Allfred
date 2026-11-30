"""ODIN's on-screen form: a hovering single-optic sentinel (gold ring, cyan iris) with two ravens - Huginn and Muninn.

  idle       slow drift, iris follows your cursor, ravens circle
  listening  ring and iris turn deep gold, rings pulse with your voice level
  thinking   cyan arcs spin round the ring, the eye scans
  speaking   a radial waveform runs round the ring
  happy      a ripple of light
  error      red ring, flickering eye
  sleep      eye nearly shut

Drag him anywhere (he drifts back to the taskbar line). Click = ripple, double-click = wake, right-click = menu.
"""
from __future__ import annotations

import math
import random
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QCursor, QFont, QFontMetrics, QGuiApplication, QPainter, QPainterPath, QPen,
                           QRadialGradient)
from PySide6.QtWidgets import QMenu, QWidget

# ring (and glow / bubble border) colour per state
ACCENT = {
    "idle": "#E0B341", "listening": "#FFB000", "thinking": "#E0B341", "speaking": "#E0B341",
    "happy": "#FFD866", "error": "#F43F5E", "sleep": "#7A7458",
}
# iris colour per state
IRIS = {
    "idle": "#00E5FF", "listening": "#FFB000", "thinking": "#00E5FF", "speaking": "#38E8FF",
    "happy": "#FFD866", "error": "#FF6B81", "sleep": "#4B6670",
}
CYAN = QColor("#00E5FF")


def _mix(a: QColor, b: QColor, t: float) -> QColor:
    return QColor(int(a.red() + (b.red() - a.red()) * t), int(a.green() + (b.green() - a.green()) * t),
                  int(a.blue() + (b.blue() - a.blue()) * t))


class Companion(QWidget):
    wake_requested = Signal()
    patrol_changed = Signal(bool)
    quit_requested = Signal()
    logs_requested = Signal()

    BOT_W = 190
    BOT_H = 160
    R = 30  # ring radius

    def __init__(self, scale: float = 1.0, patrol: bool = True, speed: float = 1.4):
        flags = (Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus
                 | Qt.NoDropShadowWindowHint)
        super().__init__(None, flags)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("ODIN")
        self.s = float(scale)
        self.speed = float(speed)
        self.patrol = bool(patrol)
        self._font = QFont("Segoe UI", 10)

        self.state = "idle"
        self.temp_state = ("", 0.0)
        self.color = QColor(ACCENT["idle"])
        self.iris = QColor(IRIS["idle"])
        self.t = 0.0
        self.level = 0.0
        self._level_target = 0.0
        self.gx = self.gy = 0.0
        self.tilt = 0.0
        self.open = 1.0
        self.pulse = 0.0
        self.dir = 1
        self.mode = "pause"
        self.mode_until = time.time() + 1.5
        self.cx = 400.0
        self.py = 0.0
        self.falling = False
        self.dragging = False
        self.bounce = 0.0
        self.blink_next = time.time() + 3
        self.blink_until = 0.0
        self.ring_angle = 0.0

        self.bubble_text = ""
        self.bubble_alpha = 0.0
        self.bubble_until = 0.0
        self._bub = (0, 0)

        self._press_gp = None
        self._press_cx = self._press_py = 0.0
        self._geom = (0, 0, 0, 0)
        self._left = 0
        g = self._screen()
        self.cx = g.left() + g.width() * 0.65
        self._last = time.monotonic()
        self.timer = QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self._tick)

    # ------------------------------------------------------------------ public API
    def start(self) -> None:
        self._apply_geometry()
        self.show()
        self.timer.start()

    def set_state(self, s: str) -> None:
        self.state = s
        if s != "idle":
            self.mode = "pause"
            self.mode_until = time.time() + 2

    def set_level(self, x: float) -> None:
        self._level_target = max(0.0, min(1.0, x))

    def react(self, kind: str = "happy", secs: float = 1.2) -> None:
        self.temp_state = (kind, time.time() + secs)
        self.bounce = 1.0
        self.pulse = 1.0

    def say_bubble(self, text: str, secs: float | None = None) -> None:
        self.bubble_text = text
        self._layout_bubble()
        self.bubble_alpha = max(self.bubble_alpha, 0.05)
        self.bubble_until = time.time() + (secs if secs is not None else max(3.5, len(text) * 0.065 + 2.0))

    def hide_bubble(self) -> None:
        self.bubble_until = 0

    def set_patrol(self, on: bool) -> None:
        self.patrol = on
        if not on:
            self.mode = "pause"
        self.patrol_changed.emit(on)

    # ------------------------------------------------------------------ layout
    def _screen(self):
        return QGuiApplication.primaryScreen().availableGeometry()

    def _layout_bubble(self) -> None:
        if not self.bubble_text:
            self._bub = (0, 0)
            return
        fm = QFontMetrics(self._font)
        r = fm.boundingRect(0, 0, 260, 3000, int(Qt.TextWordWrap | Qt.AlignLeft), self.bubble_text)
        self._bub = (r.width() + 30, r.height() + 22)

    def _design_size(self) -> tuple[float, float]:
        bw, bh = self._bub
        dw = max(self.BOT_W, bw + 10)
        dh = self.BOT_H + (bh + 18 if self.bubble_text else 0)
        return dw, dh

    def _apply_geometry(self) -> None:
        dw, dh = self._design_size()
        W, H = int(dw * self.s), int(dh * self.s)
        g = self._screen()
        left = int(self.cx - W / 2)
        left = max(g.left(), min(left, g.right() - W + 1))
        top = int(g.bottom() + 1 - self.py - H)
        geom = (left, top, W, H)
        if geom != self._geom:
            self._geom = geom
            self.setGeometry(*geom)
        self._left = left

    # ------------------------------------------------------------------ animation loop
    def _eff_state(self) -> str:
        if self.state == "idle" and time.time() < self.temp_state[1]:
            return self.temp_state[0]
        return self.state

    def _pick_mode(self) -> None:
        now = time.time()
        r = random.random()
        if not self.patrol:
            self.mode, self.mode_until = "pause", now + 4
        elif r < 0.55:
            self.mode, self.dir, self.mode_until = "walk", random.choice((-1, 1)), now + random.uniform(4, 10)
        elif r < 0.75:
            self.mode, self.mode_until = "pause", now + random.uniform(2, 5)
        elif r < 0.88:
            self.mode, self.mode_until = "wave", now + 1.8  # ripple greeting
        else:
            self.mode, self.mode_until = "look", now + 3  # scanning glance

    @property
    def walking(self) -> bool:
        return (self.mode == "walk" and self.state == "idle" and not self.dragging and not self.falling
                and self.py <= 0.5 and self.patrol)

    def _tick(self) -> None:
        now_m = time.monotonic()
        dt = min(0.1, now_m - self._last)
        self._last = now_m
        self.t += dt
        now = time.time()
        eff = self._eff_state()

        self.color = _mix(self.color, QColor(ACCENT.get(eff, ACCENT["idle"])), 0.18)
        self.iris = _mix(self.iris, QColor(IRIS.get(eff, IRIS["idle"])), 0.18)
        self.level += (self._level_target - self.level) * 0.35
        self.bounce *= 0.92
        self.pulse = max(0.0, self.pulse - dt * 1.1)
        spin = {"thinking": 130, "listening": 60, "speaking": 45}.get(eff, 18)
        self.ring_angle = (self.ring_angle + dt * spin) % 360

        if now > self.blink_next:
            self.blink_until = now + 0.15
            self.blink_next = now + random.uniform(3, 6.5)
        target_open = 0.07 if eff == "sleep" else 0.62 if eff == "happy" else 1.0
        if now < self.blink_until:
            target_open = 0.05
        self.open += (target_open - self.open) * 0.5

        if self.bubble_text:
            if now < self.bubble_until:
                self.bubble_alpha = min(1.0, self.bubble_alpha + dt * 6)
            else:
                self.bubble_alpha = max(0.0, self.bubble_alpha - dt * 4)
                if self.bubble_alpha <= 0.0:
                    self.bubble_text = ""
                    self._layout_bubble()

        g = self._screen()
        if self.falling:  # drift back down to the taskbar line
            self.py = max(0.0, self.py - (self.py * 7 + 40) * dt)
            if self.py <= 0.5:
                self.py, self.falling, self.bounce = 0.0, False, 0.6
        elif not self.dragging and self.state == "idle":
            if now > self.mode_until:
                self._pick_mode()
            if self.walking:
                self.cx += self.dir * self.speed * dt * 60
                margin = 95 * self.s
                if self.cx > g.right() - margin:
                    self.dir = -1
                elif self.cx < g.left() + margin:
                    self.dir = 1
            self.cx = max(g.left() + 40, min(self.cx, g.right() - 40))

        # gentle lean into the glide
        self.tilt += ((self.dir * 6.0 if self.walking else 0.0) - self.tilt) * 0.1

        # gaze: follow the cursor, scan when thinking / looking
        if eff == "thinking":
            tgt = (math.sin(self.t * 3.5), 0.0)
        elif eff == "sleep":
            tgt = (0.0, 0.0)
        elif self.mode == "look" and self.state == "idle":
            tgt = (math.sin(self.t * 1.6), 0.25 * math.sin(self.t * 2.3))
        else:
            cur = QCursor.pos()
            cy_win = self._geom[1] + (self._design_size()[1] - 72) * self.s
            dx, dy = cur.x() - self.cx, cur.y() - cy_win
            dist = math.hypot(dx, dy)
            k = min(1.0, dist / 260.0)
            tgt = (dx / dist * k, dy / dist * k) if dist > 1 else (0.0, 0.0)
        self.gx += (tgt[0] - self.gx) * 0.25
        self.gy += (tgt[1] - self.gy) * 0.25

        self._apply_geometry()
        self.update()

    # ------------------------------------------------------------------ painting
    def _c(self, alpha: int = 255) -> QColor:
        c = QColor(self.color)
        c.setAlpha(max(0, min(255, int(alpha))))
        return c

    def _i(self, alpha: int = 255) -> QColor:
        c = QColor(self.iris)
        c.setAlpha(max(0, min(255, int(alpha))))
        return c

    def paintEvent(self, _ev) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        p.scale(self.s, self.s)
        dw, dh = self._design_size()
        bx = (self.cx - self._left) / self.s
        self._draw_bubble(p, dw, bx)
        self._draw_sentinel(p, bx, dh)
        p.end()

    def _draw_bubble(self, p: QPainter, dw: float, bx: float) -> None:
        if not self.bubble_text or self.bubble_alpha <= 0.02:
            return
        bw, bh = self._bub
        x, y = (dw - bw) / 2, 2.0
        rect = QRectF(x, y, bw, bh)
        p.setOpacity(self.bubble_alpha)
        tx = min(max(bx, x + 20), x + bw - 20)
        path = QPainterPath()
        path.addRoundedRect(rect, 13, 13)
        tail = QPainterPath()
        tail.moveTo(tx - 8, rect.bottom() - 0.5)
        tail.lineTo(tx, rect.bottom() + 10)
        tail.lineTo(tx + 8, rect.bottom() - 0.5)
        tail.closeSubpath()
        path = path.united(tail)
        p.setBrush(QColor(10, 12, 18, 238))
        p.setPen(QPen(self._c(215), 1.5))
        p.drawPath(path)
        p.setPen(QColor("#F3ECD8"))
        p.setFont(self._font)
        p.drawText(QRectF(x + 15, y + 11, bw - 30, bh - 22), int(Qt.TextWordWrap | Qt.AlignLeft), self.bubble_text)
        p.setOpacity(1.0)

    def _raven(self, p: QPainter, x: float, y: float, face: int, flap: float, scale: float) -> None:
        p.save()
        p.translate(x, y)
        p.scale(face * scale, scale)
        path = QPainterPath()
        path.addEllipse(QPointF(0, 0), 4.6, 2.2)            # body
        path.addEllipse(QPointF(4.3, -0.9), 1.9, 1.7)       # head
        beak = QPainterPath()
        beak.moveTo(5.8, -1.3)
        beak.lineTo(8.4, -0.5)
        beak.lineTo(5.8, -0.1)
        beak.closeSubpath()
        tail = QPainterPath()
        tail.moveTo(-3.8, -0.6)
        tail.lineTo(-8.2, -1.2)
        tail.lineTo(-7.2, 1.3)
        tail.closeSubpath()
        wing = QPainterPath()
        wing.moveTo(-1.5, -1.0)
        wing.quadTo(-3.5, -9.5 * flap, -8.5, -7.0 * flap - 1)
        wing.lineTo(0.5, -0.4)
        wing.closeSubpath()
        under = QPainterPath()
        under.moveTo(-1.0, 0.8)
        under.quadTo(-3.0, 6.5 * flap, -7.5, 4.0 * flap + 0.5)
        under.lineTo(0.5, 0.6)
        under.closeSubpath()
        p.setBrush(QColor("#090C13"))
        p.setPen(QPen(QColor(0, 229, 255, 150), 0.8))
        for sub in (path, beak, tail, wing, under):
            p.drawPath(sub)
        p.restore()

    def _draw_sentinel(self, p: QPainter, bx: float, dh: float) -> None:
        eff = self._eff_state()
        lifted = self.dragging or self.falling or self.py > 1
        R = self.R
        if self.walking:
            bob = math.sin(self.t * 3.0) * 3.0
        elif lifted:
            bob = math.sin(self.t * 5) * 3.5
        else:
            bob = math.sin(self.t * 1.7) * 3.0
        bob += abs(math.sin(self.t * 12)) * 9 * self.bounce
        bcy = dh - 72 - bob

        # shadow on the "ground" - shrinks as he floats up
        if not lifted:
            sh = max(0.55, 1 - (bob + 3) / 22)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 62))
            p.drawEllipse(QPointF(bx, dh - 4), 22 * sh, 3.6 * sh)

        # glow
        gl = QRadialGradient(QPointF(bx, bcy), 82)
        gl.setColorAt(0, self._c(78))
        gl.setColorAt(1, self._c(0))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(gl))
        p.drawEllipse(QPointF(bx, bcy), 82, 82)

        # repulsor glow underneath
        fl = 0.75 + random.random() * 0.25
        rg = QRadialGradient(QPointF(bx, bcy + R + 13), 18)
        rg.setColorAt(0, QColor(0, 229, 255, int(150 * fl)))
        rg.setColorAt(1, QColor(0, 229, 255, 0))
        p.setBrush(QBrush(rg))
        p.drawEllipse(QPointF(bx, bcy + R + 13), 17 * (1.4 if lifted else 1.0), 5.5 * fl)

        # listening: pulses that swell with the voice
        if eff == "listening":
            for i in range(3):
                ph = (self.t * 0.9 + i / 3) % 1.0
                r = R + 8 + ph * (30 + 28 * self.level)
                p.setPen(QPen(self._c((1 - ph) * 190), 2.2))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(QPointF(bx, bcy), r, r)

        # ripple (click / greeting / done)
        if self.pulse > 0:
            rr = R + 4 + (1 - self.pulse) * 44
            p.setPen(QPen(QColor(0, 229, 255, int(210 * self.pulse)), 2.4))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(bx, bcy), rr, rr)
        elif self.mode == "wave" and self.state == "idle":
            ph = (self.t * 0.8) % 1.0
            rr = R + 4 + ph * 36
            p.setPen(QPen(QColor(0, 229, 255, int(170 * (1 - ph))), 2.0))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(bx, bcy), rr, rr)

        # Huginn & Muninn - the part of each orbit behind him
        orbit = []
        for k, ph in enumerate((0.0, math.pi)):
            a = self.t * (0.9 if k == 0 else 0.8) + ph
            x = bx + math.cos(a) * 66
            y = bcy - 6 + math.sin(a) * 25
            orbit.append((math.sin(a), x, y, 1 if math.sin(a) < 0 else -1,
                          0.3 + 0.7 * abs(math.sin(self.t * 9 + k * 1.7)), 1.45 + 0.4 * (math.sin(a) + 1) / 2))
        for depth, x, y, face, flap, sc in orbit:
            if depth <= 0:
                self._raven(p, x, y, face, flap, sc)

        # ---- body (rotated for the glide lean)
        p.save()
        p.translate(bx, bcy)
        p.rotate(self.tilt)

        # radial waveform while speaking
        if eff == "speaking":
            pen = QPen(self._i(215), 2.1)
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            for i in range(36):
                h = 2 + 8 * abs(math.sin(self.t * 10 + i * 0.9)) * (0.55 + 0.45 * math.sin(self.t * 3 + i))
                p.save()
                p.rotate(i * 10)
                p.drawLine(QPointF(R + 10, 0), QPointF(R + 10 + h, 0))
                p.restore()

        # thinking: three cyan arcs
        if eff == "thinking":
            pen = QPen(CYAN, 2.8)
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            rr = R + 12
            for i in range(3):
                p.drawArc(QRectF(-rr, -rr, rr * 2, rr * 2), int((self.ring_angle + i * 120) * 16), 52 * 16)

        # dark disc
        dg = QRadialGradient(QPointF(0, -4), R)
        dg.setColorAt(0, QColor("#1C2436"))
        dg.setColorAt(1, QColor("#04060B"))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(dg))
        p.drawEllipse(QPointF(0, 0), R, R)

        # golden ring
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(self._c(80), 11))
        p.drawEllipse(QPointF(0, 0), R, R)
        p.setPen(QPen(self._c(255), 5.2))
        p.drawEllipse(QPointF(0, 0), R, R)
        p.setPen(QPen(QColor(255, 244, 200, 150), 1.1))
        p.drawEllipse(QPointF(0, 0), R + 2.4, R + 2.4)

        # rune ticks
        p.save()
        p.rotate(self.ring_angle)
        p.setPen(QPen(self._c(175), 1.4))
        for _ in range(24):
            p.drawLine(QPointF(R + 6, 0), QPointF(R + 9.5, 0))
            p.rotate(15)
        p.restore()

        self._draw_eye(p, eff)
        p.restore()

        # the part of each orbit in front of him
        for depth, x, y, face, flap, sc in orbit:
            if depth > 0:
                self._raven(p, x, y, face, flap, sc)

    def _draw_eye(self, p: QPainter, eff: str) -> None:
        ir = 17.0
        open_ = max(0.06, min(1.0, self.open))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#02030A"))
        p.drawEllipse(QPointF(0, 0), ir + 2.5, ir + 2.5)

        clip = QPainterPath()
        clip.addEllipse(QPointF(0, 0), ir + 1.0, (ir + 1.0) * open_)
        p.save()
        p.setClipPath(clip)
        ig = QRadialGradient(QPointF(0, 0), ir)
        ig.setColorAt(0, self.iris.lighter(125))
        ig.setColorAt(0.62, self.iris)
        ig.setColorAt(1, self.iris.darker(240))
        p.setBrush(QBrush(ig))
        p.drawEllipse(QPointF(0, 0), ir, ir)

        ox, oy = self.gx * 6.5, self.gy * 6.5
        if eff == "error":
            ox += random.uniform(-1.4, 1.4)
            oy += random.uniform(-1.4, 1.4)
        pr = 6.0 + (self.level * 3.2 if eff == "listening" else 0) + (math.sin(self.t * 12) * 1.1 if eff == "speaking" else 0)
        # fibres
        p.setPen(QPen(QColor(0, 0, 0, 70), 0.8))
        for i in range(20):
            a = i * (2 * math.pi / 20)
            p.drawLine(QPointF(ox + math.cos(a) * pr, oy + math.sin(a) * pr),
                       QPointF(math.cos(a) * (ir - 1), math.sin(a) * (ir - 1)))
        # pupil + catchlight
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#020308"))
        p.drawEllipse(QPointF(ox, oy), pr * 0.82, pr * 1.12)
        p.setBrush(QColor(255, 255, 255, 215))
        p.drawEllipse(QPointF(ox - 2.4, oy - 3.0), 1.7, 1.7)
        p.restore()

        if open_ < 0.96:  # lids
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(self._c(255), 1.7))
            p.drawEllipse(QPointF(0, 0), ir + 1.0, (ir + 1.0) * open_)

    # ------------------------------------------------------------------ mouse
    def mousePressEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.LeftButton:
            self._press_gp = e.globalPosition()
            self._press_cx, self._press_py = self.cx, self.py
        elif e.button() == Qt.RightButton:
            self._menu(e.globalPosition().toPoint())

    def mouseMoveEvent(self, e) -> None:  # noqa: N802
        if self._press_gp is None or not (e.buttons() & Qt.LeftButton):
            return
        d = e.globalPosition() - self._press_gp
        if not self.dragging and (abs(d.x()) > 4 or abs(d.y()) > 4):
            self.dragging = True
            self.falling = False
        if self.dragging:
            self.cx = self._press_cx + d.x()
            self.py = max(0.0, self._press_py - d.y())

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802
        if e.button() != Qt.LeftButton:
            return
        if self.dragging:
            self.dragging = False
            if self.py > 1:
                self.falling = True
        elif self._press_gp is not None:
            self.react("happy", 1.0)
        self._press_gp = None

    def mouseDoubleClickEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.LeftButton:
            self.wake_requested.emit()

    def _menu(self, pos) -> None:
        m = QMenu(self)
        m.setStyleSheet("QMenu{background:#0E1117;color:#F3ECD8;border:1px solid #E0B341;padding:4px}"
                        "QMenu::item{padding:6px 18px}QMenu::item:selected{background:#3a2f12}")
        m.addAction("Speak to ODIN", self.wake_requested.emit)
        m.addAction("Hold position" if self.patrol else "Patrol the realm", lambda: self.set_patrol(not self.patrol))
        m.addAction("Show log folder", self.logs_requested.emit)
        m.addSeparator()
        m.addAction("Dismiss ODIN", self.quit_requested.emit)
        m.exec(pos)
