"""ODIN orchestrator: hotkey / double-click -> record -> Whisper -> brain -> action -> voice + animation."""
from __future__ import annotations

import ctypes
import logging
import logging.handlers
import os
import sys
import threading
import time

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from datetime import datetime

from . import config, gigdesk, launcher, remote, upkeep, winctl
from .actions import Actions, Result
from .appindex import AppIndex
from .brain import Brain, needs_precise
from .hotkey import Hotkey
from .knowledge import Knowledge
from .lines import say
from .tts import Speaker
from .ui import Companion
from .voice import STT, Recorder
from .wake import WakeListener
from .wakeword import is_wake

log = logging.getLogger("odin")
FOLLOWUP_MIN_CONF = -1.0   # follow-up speech this unsure is treated as noise
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def setup_logging(cfg: dict) -> None:
    f = cfg["paths"]["data_dir"] / "logs" / "odin.log"
    h = logging.handlers.RotatingFileHandler(f, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(h)
    if sys.stderr:  # console run (pythonw has none)
        sh = logging.StreamHandler()
        sh.setFormatter(h.formatter)
        root.addHandler(sh)


def single_instance() -> bool:
    k = ctypes.windll.kernel32
    k.CreateMutexW(None, False, "Local\\OdinCompanion_v1")
    return k.GetLastError() != 183  # ERROR_ALREADY_EXISTS


def make_icon() -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(QColor(0, 0, 0, 0))
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor("#0B0F17"))
    p.setPen(QColor("#00E5FF"))
    p.drawEllipse(6, 6, 52, 52)
    p.setBrush(QColor("#00E5FF"))
    p.setPen(QColor(0, 0, 0, 0))
    p.drawRoundedRect(18, 26, 12, 12, 4, 4)
    p.drawRoundedRect(34, 26, 12, 12, 4, 4)
    p.end()
    return QIcon(pm)


class Odin(QObject):
    sig_phase = Signal(str)
    sig_level = Signal(float)
    sig_heard = Signal(str)
    sig_result = Signal(object)
    sig_announce = Signal(str, str)      # (text, kind): something ODIN volunteers - reminders, alerts, health nudges
    sig_remote_ui = Signal(object)       # a ui command (timer, patrol) from a phone order, applied on the Qt thread

    def __init__(self, app: QApplication, cfg: dict):
        super().__init__()
        self.app, self.cfg = app, cfg
        self.user = cfg["user_name"]
        self.phase = "idle"
        self._finish = threading.Event()
        self._cancel = threading.Event()
        self._worker: threading.Thread | None = None

        c = cfg["companion"]
        self.companion = Companion(scale=c["scale"], patrol=c["patrol"], speed=c["speed"])
        self.speaker = Speaker(cfg)
        self.apps = AppIndex(cfg["paths"]["data_dir"], cfg["apps"]["browser"], cfg["apps"].get("browser_path", ""))
        self.brain = Brain(cfg)
        self.actions = Actions(cfg, self.apps)
        kdir = cfg["root"] / "knowledge"
        kdir.mkdir(exist_ok=True)
        self.knowledge = Knowledge(cfg["paths"]["data_dir"], [kdir, cfg["paths"]["data_dir"] / "notes.md", *cfg["knowledge"]["folders"]])
        self.actions.brain, self.actions.knowledge = self.brain, self.knowledge
        # Alfred's duties: idle-app closer, guard, wellbeing (see upkeep.py)
        up = cfg["upkeep"]
        self.idle = upkeep.IdleTracker(up["idle_hours"], up["protected"], tick_s=60, protected_paths=up.get("protected_paths", []))
        self.wb = upkeep.Wellbeing(cfg)
        self.actions.idle_tracker, self.actions.wellbeing = self.idle, self.wb
        self.guard = upkeep.Guard({"disk": upkeep.disk_probe, "ram": upkeep.make_ram_probe(), "battery": upkeep.battery_probe,
                                   "defender": upkeep.throttled(upkeep.defender_probe, 6 * 3600)})
        self._idle_log = upkeep.idle_log_writer(cfg["paths"]["data_dir"] / "logs" / "idle-closer.log")
        ka = cfg["keepalive"]
        self.keepalive = launcher.KeepAlive(cfg, launcher.make_is_running({n.lower() for n in ka["exe_names"]}),
                                            launcher.make_launch(cfg["apps"].get("browser_path", "")))
        self.remote = remote.Remote(cfg, self._phone_command)     # orders from the phone, through a private Discord DM
        self.gigdesk = gigdesk.GigDesk(cfg, brain=self.brain)        # Fiverr / Upwork notification mail, scam check, drafts (reads only)
        self.actions.gigdesk = self.gigdesk
        self._announce_q: list[tuple[str, str]] = []
        self._duty_n = 0
        self._sweeping = False
        self._gig_busy = False
        self.recorder = Recorder(cfg)
        self.stt = STT(cfg)
        self._followup_pending = False   # after he finishes speaking, listen again without needing his name
        self._turns = 0                  # follow-ups in a row (capped)
        self._quiet_until = 0.0  # wake listener stays deaf until this time (so he never hears his own voice)
        wm = (cfg["voice"].get("wake_model") or "").strip()
        self.stt_wake = STT(cfg, name=wm) if wm and wm != cfg["voice"]["whisper_model"] else self.stt
        self.fast = bool(cfg["voice"].get("fast_commands", True)) and self.stt_wake is not self.stt  # fast model first for commands too
        self.wake = WakeListener(cfg, self.stt_wake, self._wake_gate)
        self.wake.triggered.connect(self._on_wake_word)
        self.hotkey = Hotkey([cfg["voice"]["hotkey"], *cfg["voice"].get("hotkey_fallbacks", [])])
        self.active_hotkey = cfg["voice"]["hotkey"]

        self.hotkey.triggered.connect(self.on_wake)
        self.hotkey.failed.connect(self._hotkey_failed)
        self.hotkey.registered.connect(self._hotkey_registered)
        self.companion.wake_requested.connect(self.on_wake)
        self.companion.quit_requested.connect(self.quit)
        self.companion.logs_requested.connect(self._open_logs)
        self.speaker.finished.connect(self._speech_done)
        self.sig_phase.connect(self._set_phase)
        self.sig_level.connect(self.companion.set_level)
        self.sig_heard.connect(lambda t: self.companion.say_bubble(f"“{t}”", 6))
        self.sig_result.connect(self._on_result)
        self.sig_announce.connect(self._announce)
        self.sig_remote_ui.connect(self._apply_ui)
        self._build_tray()

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        self.companion.start()
        self.hotkey.start()
        if self.cfg["voice"].get("wake_word", True):
            self.wake.start()
            self.a_wake.blockSignals(True)
            self.a_wake.setChecked(True)
            self.a_wake.blockSignals(False)
            self._update_tooltip()
        threading.Thread(target=self._background_init, daemon=True).start()
        self._kt = QTimer(self)
        self._kt.timeout.connect(self.knowledge.refresh_async)     # pick up new files every ten minutes
        self._kt.start(600_000)
        self._dt = QTimer(self)
        self._dt.timeout.connect(self._duty_tick)                   # once a minute: reminders, Claude's inbox, health nudges, idle apps
        self._dt.start(60_000)
        QTimer.singleShot(25_000, self._duty_tick)
        self.remote.relay_handler = self._relay_command
        self.remote.start()                                         # no-op unless [remote] is set up
        threading.Thread(target=self._boot_ping, name="boot-ping", daemon=True).start()
        if self.cfg["companion"]["greet_on_start"]:
            QTimer.singleShot(1200, lambda: (self.companion.say_bubble(say("awaken", u=self.user, hotkey=self.active_hotkey.replace("+", " + ").title().replace(" + ", "+")), 6),
                                            self.companion.react("happy", 1.5)))
        log.info("Odin started (model=%s, hotkey=%s)", self.cfg["brain"]["model"], self.cfg["voice"]["hotkey"])

    def _background_init(self) -> None:
        try:
            self.apps.refresh()
        except Exception:  # noqa: BLE001
            log.exception("app index")
        self.actions.warm()
        self.knowledge.refresh()
        ok, info = self.brain.ping()
        if not ok:
            log.warning("Ollama model %s not available: %s", self.cfg["brain"]["model"], info)
        if self.cfg["voice"]["preload_stt"]:
            try:
                self.stt.load()
                if self.stt_wake is not self.stt:
                    self.stt_wake.load()
            except Exception:  # noqa: BLE001
                log.exception("whisper preload failed")

    def _boot_ping(self) -> None:
        """Tell the owner's phone ODIN is up (Windows starts him late, so he cannot see it on the screen yet). Waits for the network;
        says nothing if it already did in the last five minutes, so a quick restart is not a flood."""
        if not self.remote.enabled or not self.cfg.get("remote", {}).get("boot_ping", False):
            return                                                  # the owner: no "I am awake" text on every start (set boot_ping = true to bring it back)
        marker = self.cfg["paths"]["data_dir"] / "last_boot_ping.txt"
        try:
            if time.time() - float(marker.read_text().strip()) < 300:
                return
        except (OSError, ValueError):
            pass
        for _ in range(12):                                         # the network may not be up yet: try for about three minutes
            if self.remote.send_to("awake", f"ODIN is awake, {self.user}."):
                try:
                    marker.write_text(str(time.time()))
                except OSError:
                    pass
                return
            time.sleep(15)

    def _relay_command(self, text: str) -> str:
        """A message in #claude-tasks (runs on the remote thread): queued for Claude, not answered by ODIN's own brain."""
        return remote.run_relay(text, self.actions.tasks)

    def _phone_command(self, text: str) -> str:
        """An order from the owner's phone (runs on the remote thread). Same brain and actions, with the phone's limits."""
        return remote.run_phone_command(text, self.actions, self.brain, self.sig_remote_ui.emit)

    def quit(self) -> None:
        self.remote.stop()
        self.wake.stop()
        self.hotkey.stop()
        self.tray.hide()
        self.app.quit()

    # ------------------------------------------------------------------ tray
    def _build_tray(self) -> None:
        self.tray = QSystemTrayIcon(make_icon(), self)
        self.tray.setToolTip("ODIN")
        m = QMenu()
        a_talk = QAction("Speak to ODIN (" + self.cfg["voice"]["hotkey"] + ")", m)
        a_talk.triggered.connect(self.on_wake)
        self.a_patrol = QAction("Patrol the realm", m, checkable=True)
        self.a_patrol.setChecked(self.companion.patrol)
        self.a_patrol.toggled.connect(self.companion.set_patrol)
        self.companion.patrol_changed.connect(self.a_patrol.setChecked)
        self.a_wake = QAction('Listen for "Odin"', m, checkable=True)
        self.a_wake.toggled.connect(self._set_wake)
        self.a_conv = QAction("Conversation mode (keep listening)", m, checkable=True)
        self.a_conv.setChecked(bool(self.cfg["voice"].get("conversation", True)))
        self.a_conv.toggled.connect(self._set_conversation)
        self.a_web = QAction("Go online for answers", m, checkable=True)
        self.a_web.setChecked(bool(self.cfg["web"].get("enabled", True)))
        self.a_web.toggled.connect(self._set_web)
        self.a_auto = QAction("Start with Windows", m, checkable=True)
        self.a_auto.setChecked(self._autostart_enabled())
        self.a_auto.toggled.connect(self._set_autostart)
        a_log = QAction("Show log folder", m)
        a_log.triggered.connect(self._open_logs)
        a_quit = QAction("Dismiss ODIN", m)
        a_quit.triggered.connect(self.quit)
        for a in (a_talk, self.a_wake, self.a_conv, self.a_web, self.a_patrol, self.a_auto, a_log):
            m.addAction(a)
        m.addSeparator()
        m.addAction(a_quit)
        self._tray_menu = m
        self.tray.setContextMenu(m)
        self.tray.activated.connect(lambda r: self.on_wake() if r == QSystemTrayIcon.Trigger else None)
        self.tray.show()

    def _set_wake(self, on: bool) -> None:  # only ever runs from the user clicking the tray menu
        if on:
            self.wake.start()
        else:
            self.wake.stop()
        self._update_tooltip()
        self.companion.say_bubble(say("wake_on" if on else "wake_off", hotkey=self.active_hotkey), 4)

    def _set_conversation(self, on: bool) -> None:  # only ever runs from the user clicking the tray menu
        self.cfg["voice"]["conversation"] = bool(on)
        self.companion.say_bubble("I keep listening after I speak." if on else "I wait for my name each time.", 3)

    def _set_web(self, on: bool) -> None:  # only ever runs from the user clicking the tray menu
        self.cfg["web"]["enabled"] = bool(on)
        self.actions.web_cfg["enabled"] = bool(on)
        self.companion.say_bubble("I may look to the wider world." if on else "I stay within my own library.", 3)

    def _update_tooltip(self) -> None:
        self.tray.setToolTip('ODIN - say "Odin" or press ' + self.active_hotkey if self.wake.running else "ODIN - press " + self.active_hotkey)

    def _open_logs(self) -> None:
        os.startfile(str(self.cfg["paths"]["data_dir"] / "logs"))  # noqa: S606

    def _autostart_enabled(self) -> bool:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
                winreg.QueryValueEx(k, "OdinCompanion")
            return True
        except OSError:
            return False

    def _set_autostart(self, on: bool) -> None:  # only ever runs from the user clicking the tray menu
        import winreg
        root = self.cfg["root"]
        pyw = sys.executable.replace("python.exe", "pythonw.exe")
        cmd = f'"{pyw}" "{root / "run_odin.pyw"}"'
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if on:
                winreg.SetValueEx(k, "OdinCompanion", 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(k, "OdinCompanion")
                except OSError:
                    pass
        self.companion.say_bubble("I'll start with Windows." if on else "I won't start with Windows.", 3)

    # ------------------------------------------------------------------ flow
    def _hotkey_registered(self, combo: str) -> None:
        self.active_hotkey = combo
        if combo != self.cfg["voice"]["hotkey"]:
            log.warning("primary hotkey busy, using %s", combo)

    def _hotkey_failed(self, msg: str) -> None:
        self.companion.say_bubble(f"Hotkey problem: {msg} Double-click me to talk instead.", 9)
        self.companion.react("error", 2)

    def _set_phase(self, ph: str) -> None:
        self.phase = ph
        self.companion.set_state(ph)
        if ph == "thinking":
            self.companion.say_bubble(say("thinking"), 20)

    def on_wake(self) -> None:
        if self.phase == "speaking":  # barge-in: hotkey silences Odin
            self._followup_pending = False
            self.speaker.stop()
            self._set_phase("idle")
            return
        if self.phase == "listening":  # press again = I'm done talking
            self._finish.set()
            return
        if self.phase == "thinking":
            return
        self._turns = 0
        self._finish.clear()
        self._cancel.clear()
        self._set_phase("listening")
        self.companion.say_bubble(say("listening"), 12)
        self.brain.warm()  # load the model while the user is still talking
        self._worker = threading.Thread(target=self._pipeline, name="pipeline", daemon=True)
        self._worker.start()

    def _pipeline(self, followup: bool = False) -> None:
        try:
            wait = float(self.cfg["voice"].get("followup_s", 7.0)) if followup else None
            audio = self.recorder.record(self._finish, self._cancel, self.sig_level.emit, wait_s=wait)
            self.sig_level.emit(0.0)
            if audio is None:
                if followup:                      # he had nothing more to say: back to waiting for his name, silently
                    self._turns = 0
                    self.sig_phase.emit("idle")
                else:
                    self.sig_result.emit(Result(say("heard_nothing"), ok=False, followup=False))
                return
            self.sig_phase.emit("thinking")
            text = self._understand(audio, followup)
            if not text:
                if followup:
                    self._turns = 0
                    self.sig_phase.emit("idle")
                else:
                    self.sig_result.emit(Result(say("not_caught"), ok=False, followup=False))
                return
            self._process_text(text)
        except Exception as e:  # noqa: BLE001
            log.exception("pipeline failed")
            self.sig_result.emit(Result(f"Something broke: {type(e).__name__}. Check the log.", ok=False, followup=False))

    def _begin_followup(self) -> None:
        """He just answered: keep the microphone open for a few seconds so the owner can carry on without saying 'Odin'."""
        if self.phase != "idle" or not self.cfg["voice"].get("conversation", True):
            return
        self._turns += 1
        self._finish.clear()
        self._cancel.clear()
        self._set_phase("listening")
        self.brain.warm()
        self._worker = threading.Thread(target=self._pipeline, kwargs={"followup": True}, name="followup", daemon=True)
        self._worker.start()

    def _understand(self, audio, followup: bool = False) -> str:
        """Fast model first; the accurate model only when the fast one is unsure or exact words matter."""
        if self.fast:
            text, conf = self.stt_wake.transcribe(audio, with_conf=True)
            if followup and conf < FOLLOWUP_MIN_CONF:
                return ""                         # room noise / someone else talking: not a command
            if not needs_precise(text, conf):
                return text
            log.info("fast transcript needs a second look (conf %.2f)", conf)
        return self.stt.transcribe(audio)

    def _pipeline_text(self, text: str, audio=None, conf: float = 0.0) -> None:
        """Command already heard (spoken together with his name): skip the microphone step."""
        try:
            if audio is not None and self.fast and needs_precise(text, conf):
                log.info("wake command needs a second look (conf %.2f)", conf)
                ok, rest = is_wake(self.stt.transcribe(audio))
                text = rest if ok and rest else text
            self._process_text(text)
        except Exception as e:  # noqa: BLE001
            log.exception("pipeline failed")
            self.sig_result.emit(Result(f"Something broke: {type(e).__name__}. Check the log.", ok=False, followup=False))

    def _process_text(self, text: str) -> None:
        self.sig_heard.emit(text)
        t0 = time.time()
        res = self.actions.try_approval(text)         # was he just asked to confirm something?
        if res is None:
            res = self.actions.try_pending(text)      # was he just asked "which one?"
        if res is not None:
            log.info("answered a which-one question in %.1fs -> %r", time.time() - t0, res.text)
            self.sig_result.emit(res)
            return
        intent = self.brain.decide(text)
        res = self.actions.execute(intent)
        log.info("done in %.1fs: %s -> %r", time.time() - t0, intent.action, res.text)
        self.sig_result.emit(res)

    # ------------------------------------------------------------------ wake word
    def _wake_gate(self) -> bool:
        """The wake listener may only have the mic while ODIN is idle and a moment after he last spoke."""
        return self.phase == "idle" and time.time() >= self._quiet_until

    def _on_wake_word(self, rest: str, audio=None, conf: float = 0.0) -> None:
        if self.phase != "idle":
            return
        self.companion.react("happy", 0.8)
        self._turns = 0
        if not rest:  # he was only called: listen for the command
            self.on_wake()
            return
        self._finish.clear()
        self._cancel.clear()
        self._set_phase("thinking")
        self.brain.warm()
        threading.Thread(target=self._pipeline_text, args=(rest, audio, conf), name="pipeline", daemon=True).start()

    def _on_result(self, res: Result) -> None:
        self.companion.say_bubble(res.text)
        for cmd in res.ui:
            self._apply_ui(cmd)
        self.companion.react("happy" if res.ok else "error", 1.4)
        quitting = any(c and c[0] == "quit" for c in res.ui)
        self._followup_pending = bool(
            self.cfg["voice"].get("conversation", True) and res.followup and not res.end and not quitting
            and self._turns < int(self.cfg["voice"].get("followup_max_turns", 6)))
        if self.speaker.available:
            self._set_phase("speaking")
            self.speaker.say(res.text)
        else:
            self._followup_pending = False
            self._set_phase("idle")

    def _speech_done(self) -> None:
        self._quiet_until = time.time() + 1.2
        if self.phase == "speaking":
            self._set_phase("idle")
        if self._announce_q and not self._followup_pending:
            QTimer.singleShot(1800, self._drain_announcements)
        if self._followup_pending:
            self._followup_pending = False
            QTimer.singleShot(650, self._begin_followup)   # let the room (and his echo) settle first

    def _apply_ui(self, cmd: tuple) -> None:
        kind = cmd[0]
        if kind == "patrol":
            self.companion.set_patrol(bool(cmd[1]))
        elif kind == "timer":
            secs, label = cmd[1], cmd[2]
            QTimer.singleShot(int(secs * 1000), lambda: self._timer_fired(label))
        elif kind == "quit":
            QTimer.singleShot(2200, self.quit)

    def _timer_fired(self, label: str) -> None:
        msg = say("timer_done_label", u=self.user, label=label).strip() if label else say("timer_done", u=self.user)
        self.companion.say_bubble(msg, 10)
        self.companion.react("happy", 3)
        if self.speaker.available and self.phase == "idle":
            self._set_phase("speaking")
            self.speaker.say(msg)


    # ------------------------------------------------------------------ Alfred's duties
    def _announce(self, text: str, kind: str = "") -> None:
        """Something ODIN volunteers. Spoken only when he is idle; otherwise it waits in a short queue."""
        if kind in ("reminder", "task"):
            self.actions.last_kind = kind              # so "that is done" / "snooze that" mean the thing he just told you
        self._announce_q.append((text, kind))
        del self._announce_q[:-6]
        self._drain_announcements()

    def _drain_announcements(self) -> None:
        if not self._announce_q or self.phase != "idle" or not self.speaker.available:
            return
        text, _kind = self._announce_q.pop(0)
        self.companion.say_bubble(text, 12)
        self.companion.react("happy", 2)
        self._set_phase("speaking")
        self._followup_pending = False
        self.speaker.say(text)

    def _duty_tick(self) -> None:
        """Once a minute, on the Qt thread. Quick work only; anything slow runs in a thread."""
        try:
            self._duty_n += 1
            self._drain_announcements()
            for r, kind in self.actions.reminders.tick():
                self._announce(self.actions.reminders.announce_text(r, kind, self.user), "reminder")
            tasks, tcfg = self.actions.tasks, self.cfg["tasks"]
            for rec in tasks.sync_inbox(self.cfg["root"] / "inbox"):
                self._announce(f"{self.user}. Claude has finished number {rec['id']}: {rec['title']}.", "")
            for rec in self.actions.feed.sync_inbox(self.cfg["root"] / "inbox"):
                if not self.actions.pinger.in_quiet_hours():
                    self._announce(f"{self.user}. Claude reports: {rec['title']}.", "")
                threading.Thread(target=self.remote.send_to, args=(rec["kind"], self.actions.feed.discord_text(rec)), daemon=True).start()
            for rec in tasks.take_unannounced():
                self._announce(f"{self.user}. Something needs you. {rec['title']}.", "task")
                threading.Thread(target=self.remote.send_to, args=("needs", f"**NEEDS YOU #{rec['id']}: {rec['title']}**" + (f"\n{rec['detail']}" if rec["detail"] else "")), daemon=True).start()
            for rec, what in tasks.tick(tcfg["ping_after_min"], tcfg["unresolved_after_min"]):
                if what == "ping":
                    ok, why = self.actions.pinger.send("ODIN needs you", rec["title"])
                    log.info("phone ping for task %s: %s (%s)", rec["id"], ok, why)
                    if self.cfg["remote"].get("push_pings", True) and not self.actions.pinger.in_quiet_hours():
                        threading.Thread(target=self.remote.send_to, args=("needs", f"Boss, I need you. {rec['title']}"), daemon=True).start()
                else:
                    log.info("task %s is UNRESOLVED; it goes in the morning report", rec["id"])
            if self.keepalive.enabled:
                threading.Thread(target=self._keepalive_tick, daemon=True).start()
            if self.gigdesk.enabled and not self._gig_busy and (self._duty_n == 1 or self._duty_n % self.gigdesk.poll_min == 0):
                threading.Thread(target=self._gig_tick, name="gigdesk", daemon=True).start()
            up = self.cfg["upkeep"]
            if up.get("enabled", True):
                self.idle.observe(winctl.list_windows(), winctl.foreground_hwnd(), time.time(), own=winctl.own_pids())
            key = self.wb.tick(winctl.user_idle_seconds())
            if key:
                now = datetime.now()
                self._announce(say("wb_" + key, u=self.user, hour=now.strftime("%I %p").lstrip("0")), "health")
            if up.get("enabled", True) and self._duty_n % max(1, int(up.get("sweep_min", 15))) == 0:
                threading.Thread(target=self._sweep_and_guard, daemon=True).start()
        except Exception:  # noqa: BLE001
            log.exception("duty tick failed")

    def _gig_tick(self) -> None:
        """Read the Fiverr / Upwork mail and tell the owner what arrived. Quiet hours hold the telling, not the reading: nothing is lost."""
        self._gig_busy = True
        try:
            gd = self.gigdesk
            gd.poll()
            if self.actions.pinger.in_quiet_hours():
                return
            for item in gd.take_untold():
                self.sig_announce.emit(gd.spoken(item), "gig")
                self.remote.send_to("gig", gd.full_text(item))
        except Exception:  # noqa: BLE001
            log.exception("gig tick failed")
        finally:
            self._gig_busy = False

    def _keepalive_tick(self) -> None:
        try:
            line = self.keepalive.tick()
            if line:
                log.info(line)
        except Exception:  # noqa: BLE001
            log.exception("keepalive tick failed")

    def _sweep_and_guard(self) -> None:
        if self._sweeping:
            return
        self._sweeping = True
        try:
            up = self.cfg["upkeep"]
            mode = "close" if up.get("idle_closer") == "close" else "log"
            done = self.idle.sweep(mode, upkeep.make_busy_check(), winctl.close_windows, self._idle_log)
            if done:
                self.sig_announce.emit(say("idle_closed", names=", ".join(done)), "upkeep")
            if up.get("guard", True):
                for a in self.guard.check(time.time()):
                    self.actions.alert_log.append((time.time(), a))
                    log.warning("guard: %s", a)
                    self.sig_announce.emit(say("alert", u=self.user, text=a), "alert")
        except Exception:  # noqa: BLE001
            log.exception("sweep failed")
        finally:
            self._sweeping = False


def main() -> None:
    cfg = config.load()
    setup_logging(cfg)
    if not single_instance():
        log.info("Odin already running - exiting")
        return
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("ODIN")
    j = Odin(app, cfg)
    j.start()
    sys.exit(app.exec())
