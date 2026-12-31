"""MayonakaVoice desktop client, with explicit microphone state and a switchable chat history."""
from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
from time import perf_counter
from PySide6.QtCore import (Qt, QEvent, QTimer, Signal, QObject, QSize, QPoint, QDateTime, QFileSystemWatcher)
from PySide6.QtGui import QIcon, QFont, QFontMetrics, QKeySequence, QShortcut, QTextOption, QPalette, QColor, QTextCursor
from PySide6.QtWidgets import (QApplication, QWidget, QMainWindow, QFrame, QHBoxLayout, QVBoxLayout,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QStackedWidget, QScrollArea,
    QSizePolicy, QPushButton, QDialog, QInputDialog, QMessageBox, QGraphicsDropShadowEffect, QSystemTrayIcon, QMenu)

from .controller import Controller
from .dialogs import SettingsDialog, VoicePicker, Toggle, line, request_answer, restyle
from .settings import Settings, DEFAULT_VOICE, ROOT, TTS_HOME, voices, refresh_voices, default_voice
from . import voicepack
from .delivery import files_in, style_tag
from . import paths
from .visuals import Orb, logo, icon, button, label, MUTED, PRIMARY, INK


class Events(QObject):
    occurred = Signal(str, object)


class Composer(QPlainTextEdit):
    send = Signal()
    focusChange = Signal(bool)
    def __init__(self):
        super().__init__()
        self.setObjectName("bare")
        self.setTabChangesFocus(True)
        self.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.document().setDocumentMargin(4)
        self.setFixedHeight(34)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.textChanged.connect(self.adjust_height)
        self._ime = False

    def adjust_height(self):
        rows = min(4, max(1, int(self.document().size().height())))
        self.setFixedHeight(12 + self.fontMetrics().lineSpacing() * rows)

    def inputMethodEvent(self, event):
        self._ime = bool(event.preeditString())
        super().inputMethodEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and not (event.modifiers() & Qt.ShiftModifier) and not self._ime:
            self.send.emit()
            return
        super().keyPressEvent(event)

    def focusInEvent(self, event):
        self.focusChange.emit(True)
        super().focusInEvent(event)

    def focusOutEvent(self, event):
        self.focusChange.emit(False)
        super().focusOutEvent(event)


class Bubble(QWidget):
    def __init__(self, who, text, window):
        super().__init__()
        self.who = who
        self.window = window
        self.speech = text
        if who == "agent":
            text = style_tag(text)[1]
        self.text = text
        row = QHBoxLayout(self)
        row.setContentsMargins(0,2,0,8)
        row.setSpacing(10)
        self.panel = QFrame()
        self.panel.setObjectName("userBubble" if who=="user" else "agentBubble")
        if who == "user":
            row.addStretch(1)
        else:
            av = label()
            av.setFixedSize(29,29)
            av.setProperty("artwork","avatar")
            av.setPixmap(logo(90).scaled(29,29,Qt.KeepAspectRatio,Qt.SmoothTransformation))
            row.addWidget(av, 0, Qt.AlignTop)
        row.addWidget(self.panel,0)
        if who != "user":
            row.addStretch(1)
        inner = QVBoxLayout(self.panel)
        inner.setContentsMargins(16,11,16,11)
        inner.setSpacing(7)
        self.body = label(text, "body")
        self.body.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        self.body.setWordWrap(True)
        self.body.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
        self.body.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        inner.addWidget(self.body)
        actions = QHBoxLayout()
        actions.setSpacing(3)
        self.copy = button("copy", "", MUTED, 15)
        self.copy.setFixedSize(24,23)
        self.copy.clicked.connect(self._copy)
        self.play = button("speaker", "", MUTED, 15)
        self.play.setFixedSize(24,23)
        self.play.clicked.connect(lambda: window.replay(self.speech))
        if who != "user":
            actions.addWidget(self.play)
            actions.addWidget(self.copy)
            self.files = button("link", "", MUTED, 14)
            self.files.setFixedHeight(25)
            self.files.clicked.connect(self.show_files)
            actions.addWidget(self.files)
            actions.addStretch()
            inner.addLayout(actions)
        else:
            self.play.deleteLater()
            self.copy.deleteLater()
        self.set_width(window.chat.viewport().width())
        self.translate()

    def _copy(self):
        QApplication.clipboard().setText(self.text)
        self.copy.setIcon(icon("check",PRIMARY,15))
        QTimer.singleShot(1200, self.copy, lambda: self.copy.setIcon(icon("copy",MUTED,15)))

    def translate(self):
        if self.who != "user":
            self.copy.setToolTip(self.window.tr2("复制全文","Copy reply"))
            self.play.setToolTip(self.window.tr2("朗读回复","Read aloud"))
            self.file_labels()

    def file_labels(self):
        self.references = files_in(self.text)
        self.files.setVisible(bool(self.references))
        self.files.setText(self.window.tr2(" 文件", " Files") + f" · {len(self.references)}")

    def show_files(self):
        tr = self.window.tr2
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("本条回复中的文件", "Files in this reply"))
        dlg.resize(565, 315)
        layout = QVBoxLayout(dlg)
        contents = QPlainTextEdit("\n".join(self.references))
        contents.setReadOnly(True)
        layout.addWidget(contents, 1)
        copy_all = button("copy", tr(" 复制所有路径", " Copy all paths"), style="light")
        copy_all.clicked.connect(lambda: QApplication.clipboard().setText(contents.toPlainText()))
        layout.addWidget(copy_all, 0, Qt.AlignRight)
        dlg.exec()
        dlg.deleteLater()

    def set_width(self, available):
        cap = max(200, min(715, int(available*.86)))
        fm = self.body.fontMetrics()
        natural = max((fm.horizontalAdvance(s[:170]) for s in self.text.splitlines()), default=45)
        width = min(cap, max(88, natural+40))
        if self.who != "user" and files_in(self.text):
            width = max(width, 200)
        self.panel.setFixedWidth(width)
        self.body.setFixedWidth(width-32)
        self.body.setMinimumHeight(max(fm.height()+2, self.body.heightForWidth(width-32)))

    def update_text(self, text):
        self.speech = text
        if self.who == "agent":
            text = style_tag(text)[1]
        self.text = text
        self.body.setText(text)
        if self.who != "user":
            self.file_labels()
        self.body.setMinimumHeight(0)
        self.set_width(self.window.chat.viewport().width())


class Window(QMainWindow):
    def __init__(self, cfg=None, *, autostart=True, silent_test=False, writable=True):
        super().__init__()
        self.cfg = cfg or Settings.read()
        from . import theme
        theme.apply(QApplication.instance(),self.cfg)
        self.writable = writable
        self.bus = Events(self)
        self.bus.occurred.connect(self.on_event, Qt.QueuedConnection)
        self.ctrl = Controller(self.cfg, self.bus.occurred.emit, silent_test=silent_test)
        self.loaded = False
        self.connected = False
        self.warm = False
        self.gpu = False
        self.switching = False
        self.selection_required = False
        self.closing = False
        self.phase = "idle"
        self.continue_listening = False
        self.listen_queue = 0
        self.tray = None
        self.holding = False
        self.current = self.cfg.last_thread
        self.title = ""
        self.folder = str(paths.WORKSPACE)
        self.needs_login = False
        self._setup_visible = False
        self._offered_setup = False
        self._autostart = autostart and writable
        self.rows, self.pages = [], None
        self.messages = []
        self.draft = None
        self.picker = None
        self.settings_dialog = None
        self.rules_dialog = None
        self.chat_models = ()
        self.timing = None
        self.last_text = ""
        self.last_notice = ""
        self.last_error = ""
        self._notice_id = 0
        self._last_delta = 0.
        self._pending_warm = False
        self._follow_latest = True
        self._library_changed = False
        self._bank_changed = False
        self._voice_snapshot = self._fingerprints()
        self._no_voices = voicepack.managed(TTS_HOME) and not voices()
        self._build()
        self.setProperty("mayonakaWindow",True)
        from .visuals import recolor
        recolor(self)
        self.translate()
        self.update_controls()
        self.library_watcher = QFileSystemWatcher(self)
        self.library_timer = QTimer(self)
        self.library_timer.setSingleShot(True)
        self.library_timer.timeout.connect(self.on_library_changed)
        self.library_watcher.directoryChanged.connect(lambda *_: self.library_timer.start(500))
        self._watch_folder()
        QApplication.instance().installEventFilter(self)
        if autostart:
            QTimer.singleShot(0, self.start)

    def start(self):
        from .dependencies import inspect
        checks = inspect(paths.ASR_HOME, TTS_HOME, full=False)
        self.ctrl.start()
        first_copy = ((paths.ROOT / "portable.json").is_file() and not paths.CONFIG.exists()
                      and not (paths.DATA / "settings.json").exists())
        if first_copy or any(checks.values()) or not paths.find_codex() or not paths.WORKSPACE.is_dir():
            self.offer_setup()

    def offer_setup(self):
        if self._autostart and not self._offered_setup and not self.closing:
            self._offered_setup = True
            QTimer.singleShot(0, self, self.setup)

    def setup(self):
        if self._setup_visible or self.closing or self.ctrl.job:
            return
        from .setup_ui import SetupDialog
        self._setup_visible = True
        dlg = SetupDialog(self, self.cfg.en, signed_in=self.connected and not self.needs_login)
        ok = dlg.exec() == QDialog.Accepted
        self._setup_visible = False
        dlg.deleteLater()
        if not ok:
            return
        if dlg.model_changes:
            self._save()
            env = os.environ.copy()
            env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
            cmd = [sys.executable] if paths.FROZEN else [sys.executable, str(ROOT / "main.py")]
            try:
                subprocess.Popen(cmd, cwd=str(ROOT), env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except OSError:
                self.show_notice(self.tr2("路径已保存，请手动重启 MayonakaVoice。", "Paths saved. Restart MayonakaVoice to apply."),0)
                return
            self.close()
        else:
            if dlg.connection_changes or self.needs_login:
                self.cfg.last_thread = ""
                self._ready_chat("", "", [], str(dlg.workspace))
                self.sessions.clear()
                self._save()
            self.needs_login = False
            self.connected = self.loaded = False
            self.show_notice("")
            self.update_controls()
            self.ctrl.reconnect(dlg.workspace)

    def tr2(self, zh, en):
        return en if self.cfg.en else zh

    @staticmethod
    def _fingerprints():
        return {k: (p.path, p.fingerprint) for k,p in voicepack.scan(TTS_HOME)[0].items()}

    def _watch_folder(self):
        root = voicepack.folder(TTS_HOME)
        folder = str(root if root.is_dir() else TTS_HOME)
        if TTS_HOME.is_dir() and folder not in self.library_watcher.directories():
            self.library_watcher.addPath(folder)

    def on_library_changed(self):
        if self.closing:
            return
        self._watch_folder()
        refresh_voices()
        snap = self._fingerprints()
        if self.picker:
            self.picker.reload()
        old = self._voice_snapshot
        if old == snap:
            return
        changed = {key for key in old.keys() | snap.keys() if old.get(key) != snap.get(key)}
        self._voice_snapshot = snap
        catalog = voices(self.cfg.en, services=self.cfg.cloud_voices)
        self._no_voices = not catalog or (self.cfg.voice not in catalog and not voices())
        tr = self.tr2
        if self._no_voices:
            self.warm = False
            self.show_notice(tr("音色文件夹为空。请添加 .voma 文件。", "No voices. Add a .voma file to the voice folder."), 0)
        elif self.cfg.voice not in catalog:
            self.cfg.voice = default_voice()
            self.show_notice(tr("上一个音色已移除，已切换到 ", "Previous voice removed. Now using ") + self.cfg.label())
            self._save()
        else:
            self.show_notice(tr(f"音色库已更新，共 {len(catalog)} 个音色。", f"Voice library updated · {len(catalog)} voices."), 3300)
        if self.settings_dialog and self.settings_dialog.cfg.voice not in voices(
                services=self.settings_dialog.cfg.cloud_voices):
            self.settings_dialog.cfg.voice = self.cfg.voice
            self.settings_dialog.voice.setText("  "+self.cfg.label())
        self._bank_changed |= any(k.startswith("kokoro:") for k in changed)
        self._library_changed = True
        if self.ctrl.job:
            self._pending_warm = True
        else:
            self.rewarm_if_needed(force=True)
        self.update_controls()

    def _build(self):
        self.setWindowIcon(QIcon(logo(192)))
        self.setMinimumSize(825, 620)
        screen = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1088, max(825, screen.width()-60)), min(768, max(620, screen.height()-70)))
        base = QWidget()
        base.setObjectName("main")
        self.setCentralWidget(base)
        shell = QHBoxLayout(base)
        shell.setContentsMargins(0,0,0,0)
        shell.setSpacing(0)
        self.rail = self._rail()
        shell.addWidget(self.rail)
        pane = QVBoxLayout()
        pane.setContentsMargins(0,0,0,0)
        pane.setSpacing(0)
        shell.addLayout(pane,1)
        pane.addWidget(self._header())
        pane.addWidget(line())
        content = QVBoxLayout()
        content.setContentsMargins(34,0,34,13)
        content.setSpacing(0)
        pane.addLayout(content,1)
        self.notice = label("", "notice")
        self.notice.setWordWrap(True)
        self.notice.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.notice.hide()
        content.addWidget(self.notice)
        self.stack = QStackedWidget()
        self.stack.addWidget(self._welcome())
        self.stack.addWidget(self._conversation())
        content.addWidget(self.stack,1)
        self.controls = self._controls()
        content.addWidget(self.controls)
        content.addSpacing(15)
        content.addWidget(self._compose())
        content.addSpacing(9)
        self.foot = label("", "timing")
        self.foot.setAlignment(Qt.AlignCenter)
        self.foot.setFixedHeight(20)
        content.addWidget(self.foot)
        self.autotimer = QTimer(self)
        self.autotimer.setSingleShot(True)
        self.autotimer.timeout.connect(self._autolisten)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._search_soon)

    def _rail(self):
        w = QWidget()
        w.setObjectName("rail")
        w.setFixedWidth(266)
        layout = QVBoxLayout(w)
        layout.setContentsMargins(15,18,15,15)
        layout.setSpacing(0)
        h = QHBoxLayout()
        mark = label()
        mark.setProperty("artwork","logo")
        mark.setPixmap(logo(128).scaled(34,34,Qt.KeepAspectRatio,Qt.SmoothTransformation))
        h.addSpacing(1)
        h.addWidget(mark)
        h.addSpacing(6)
        h.addWidget(label("MayonakaVoice","brand"))
        h.addStretch()
        self.lang = button("globe", " EN", "#666e85", 15)
        self.lang.setFixedHeight(31)
        self.lang.clicked.connect(self.language)
        h.addWidget(self.lang)
        layout.addLayout(h)
        layout.addSpacing(23)
        self.new = button("plus", "", PRIMARY, 18,"new")
        self.new.setFixedHeight(41)
        self.new.clicked.connect(lambda: self.select_session(""))
        layout.addWidget(self.new)
        layout.addSpacing(12)
        search = QFrame()
        search.setObjectName("searchBox")
        row = QHBoxLayout(search)
        row.setContentsMargins(11,2,6,2)
        row.setSpacing(7)
        mag = label()
        mag.setProperty("artwork","search")
        mag.setPixmap(icon("search","#8d94a7",15).pixmap(15,15))
        row.addWidget(mag)
        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setClearButtonEnabled(True)
        self.search.returnPressed.connect(self.search_return)
        self.search.textChanged.connect(lambda: self.timer.start(330))
        row.addWidget(self.search)
        search.setFixedHeight(36)
        layout.addWidget(search)
        layout.addSpacing(15)
        recents = QHBoxLayout()
        recents.addSpacing(8)
        self.recents = label("", "caption")
        recents.addWidget(self.recents)
        recents.addStretch()
        self.refresh = button("refresh", size=15)
        self.refresh.setFixedSize(27,26)
        self.refresh.clicked.connect(self._search_soon)
        recents.addWidget(self.refresh)
        layout.addLayout(recents)
        layout.addSpacing(3)
        self.sessions = QListWidget()
        self.sessions.setIconSize(QSize(16,16))
        self.sessions.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.sessions.setTextElideMode(Qt.ElideRight)
        self.sessions.itemClicked.connect(lambda item: self.select_session(item.data(Qt.UserRole)))
        self.sessions.itemActivated.connect(lambda item: self.select_session(item.data(Qt.UserRole)))
        layout.addWidget(self.sessions,1)
        self.more = button("down",size=14)
        self.more.setFixedHeight(30)
        self.more.clicked.connect(lambda: self.ctrl.refresh(self.search.text().strip(), self.pages))
        self.more.hide()
        layout.addWidget(self.more)
        layout.addSpacing(8)
        layout.addWidget(line())
        layout.addSpacing(9)
        self.respond = Toggle("", self.cfg.proactive)
        self.respond.setProperty("rail",True)
        self.respond.clicked.connect(lambda state: self.change_mode("proactive", state))
        layout.addWidget(self.respond)
        layout.addSpacing(5)
        self.open_id = button("link", style="sidemenu", size=17)
        self.open_id.setFixedHeight(37)
        self.open_id.clicked.connect(self.by_id)
        layout.addWidget(self.open_id)
        self.guide_button = button("wave", style="sidemenu", size=17)
        self.guide_button.setFixedHeight(37)
        self.guide_button.clicked.connect(self.open_rules)
        layout.addWidget(self.guide_button)
        self.preferences = button("sliders", style="sidemenu", size=17)
        self.preferences.setFixedHeight(37)
        self.preferences.clicked.connect(self.configure)
        layout.addWidget(self.preferences)
        self.install = button("folder", style="sidemenu", size=17)
        self.install.setFixedHeight(37)
        self.install.clicked.connect(self.setup)
        layout.addWidget(self.install)
        return w

    def _header(self):
        w = QWidget()
        w.setFixedHeight(68)
        self.head_layout = QHBoxLayout(w)
        h = self.head_layout
        h.setContentsMargins(21,0,23,0)
        h.setSpacing(9)
        self.fold = button("panel", size=18)
        self.fold.setFixedSize(32,32)
        self.fold.clicked.connect(self.toggle_rail)
        h.addWidget(self.fold)
        self.heading = label("", "title")
        self.heading.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        h.addWidget(self.heading,1)
        self.copy_id = button("copy",size=15)
        self.copy_id.setFixedSize(28,29)
        self.copy_id.clicked.connect(self.copy_thread)
        h.addWidget(self.copy_id)
        self.mode = button("", style="mode")
        self.mode.setCheckable(True)
        self.mode.setFixedHeight(31)
        self.mode.clicked.connect(lambda state: self.change_mode("casual", state))
        h.addWidget(self.mode)
        self.fast = button("", style="mode")
        self.fast.setCheckable(True)
        self.fast.setFixedHeight(31)
        self.fast.clicked.connect(lambda state: self.change_mode("fast_tier", state))
        h.addWidget(self.fast)
        self.connection = label("", "neutral")
        self.connection.setFixedHeight(28)
        h.addWidget(self.connection)
        self.sound = button("speaker", size=18)
        self.sound.setFixedSize(33,33)
        self.sound.clicked.connect(self.toggle_sound)
        h.addWidget(self.sound)
        return w

    def _welcome(self):
        page = QWidget()
        h = QVBoxLayout(page)
        h.setContentsMargins(0,0,0,0)
        h.setSpacing(0)
        h.addStretch(5)
        self.orb = Orb()
        self.orb.clicked.connect(self.talk_or_stop)
        h.addWidget(self.orb,0, Qt.AlignHCenter)
        h.addSpacing(1)
        self.big = label("", "headline")
        self.big.setAlignment(Qt.AlignCenter)
        h.addWidget(self.big)
        h.addSpacing(9)
        self.tip = label("", "muted")
        self.tip.setAlignment(Qt.AlignCenter)
        self.tip.setWordWrap(True)
        h.addWidget(self.tip)
        h.addStretch(4)
        return page

    def _conversation(self):
        self.chat = QScrollArea()
        self.chat.verticalScrollBar().valueChanged.connect(self._observed_scroll)
        self.chat.setWidgetResizable(True)
        self.chat.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.chat.viewport().installEventFilter(self)
        items = QWidget()
        self.flow = QVBoxLayout(items)
        self.flow.setContentsMargins(3,18,9,12)
        self.flow.setSpacing(8)
        self.flow.addStretch()
        self.chat.setWidget(items)
        return self.chat

    def _controls(self):
        w = QWidget()
        h = QVBoxLayout(w)
        h.setContentsMargins(0,4,0,0)
        h.setSpacing(11)
        self.chat_state = label("", "muted")
        self.chat_state.setAlignment(Qt.AlignCenter)
        h.addWidget(self.chat_state)
        bar = QHBoxLayout()
        bar.setContentsMargins(0,0,0,0)
        bar.setSpacing(10)
        bar.addStretch()
        self.small_orb = Orb(compact=True)
        self.small_orb.clicked.connect(self.talk_or_stop)
        bar.addWidget(self.small_orb)
        self.talk = button("mic", "", "#ffffff", 20,"talk")
        self.talk.setFixedHeight(48)
        self.talk.setMinimumWidth(164)
        self.talk.clicked.connect(self.talk_or_stop)
        bar.addWidget(self.talk)
        bar.addStretch()
        h.addLayout(bar)
        voices_row = QHBoxLayout()
        voices_row.setSpacing(7)
        voices_row.addStretch()
        self.voice = button("wave", "", PRIMARY, 16,"chip")
        self.voice.setFixedHeight(34)
        self.voice.clicked.connect(self.change_voice)
        voices_row.addWidget(self.voice)
        self.preview = button("play", "", PRIMARY, 14,"circle")
        self.preview.setFixedSize(34,34)
        self.preview.clicked.connect(self.preview_now)
        voices_row.addWidget(self.preview)
        voices_row.addStretch()
        h.addLayout(voices_row)
        return w

    def _compose(self):
        shell = QWidget()
        row = QHBoxLayout(shell)
        row.setContentsMargins(0,0,0,0)
        row.setSpacing(0)
        self.compose = QFrame()
        self.compose.setObjectName("compose")
        self.compose.setMaximumWidth(760)
        self.compose.setMinimumHeight(51)
        box = QHBoxLayout(self.compose)
        box.setContentsMargins(15,7,9,7)
        box.setSpacing(8)
        key = label()
        key.setProperty("artwork","keyboard")
        key.setPixmap(icon("keyboard","#9297aa",19).pixmap(19,19))
        box.addWidget(key)
        self.entry = Composer()
        self.entry.send.connect(self.send)
        self.entry.textChanged.connect(self.enable_send)
        self.entry.focusChange.connect(self.composer_focus)
        box.addWidget(self.entry,1)
        self.readings = ()
        self.alternative = button("", style="light")
        self.alternative.clicked.connect(self.other_reading)
        self.alternative.hide()
        box.addWidget(self.alternative)
        self.submit = button("arrow", "", "#ffffff", 18, "send")
        self.submit.setFixedSize(34,34)
        self.submit.clicked.connect(self.send)
        box.addWidget(self.submit)
        row.addStretch(1)
        row.addWidget(self.compose,100)
        row.addStretch(1)
        return shell

    def composer_focus(self, focused):
        self.compose.setProperty("focus", focused)
        restyle(self.compose, "compose")

    def show_readings(self, first, second=""):
        draft = self.entry.toPlainText()
        prefix = draft + ("\n" if draft and not draft.endswith("\n") else "")
        self.readings = (prefix+first, prefix+second) if second and second != first else ()
        self.entry.setPlainText(prefix+first)
        self.entry.moveCursor(QTextCursor.End)
        self.entry.setFocus()

    def other_reading(self):
        if not self.alternative.isEnabled() or not self.readings or self.entry._ime:
            return
        current = self.entry.toPlainText()
        if current in self.readings:
            self.entry.setPlainText(self.readings[int(current == self.readings[0])])
            self.entry.moveCursor(QTextCursor.End)
            self.entry.setFocus()

    def translate(self):
        tr = self.tr2
        self.setWindowTitle(tr("MayonakaVoice  ·  Codex 语音助手", "MayonakaVoice  ·  Voice for Codex"))
        self.fast.setToolTip(tr("开启会对单次请求启用 Fast，可能消耗更多额度。关闭则沿用会话原档位。",
                               "Fast may use more credits. Leave off to use the session’s original tier."))
        self.mode.setToolTip(tr("点击切换工作模式与日常对话。不会更换当前模型。",
                               "Switch between work and casual chat. Keeps your current model."))
        self.lang.setText(tr(" EN", " 中文"))
        self.lang.setToolTip(tr("Switch to English", "切换到简体中文"))
        self.new.setText(tr("  新对话", "  New chat"))
        self.search.setPlaceholderText(tr("搜索会话或粘贴 ID", "Search or paste an ID"))
        self.recents.setText(tr("最近的会话", "Recent chats"))
        self.more.setText(tr("  加载更多","  Load more"))
        self.refresh.setToolTip(tr("刷新会话列表","Refresh chats"))
        self.open_id.setText(tr("  通过 ID 打开会话", "  Open by ID"))
        self.guide_button.setText(tr("  会话规则", "  Chat rules"))
        self.guide_button.setToolTip(tr(
            "先打开会话或发出第一条消息。可单独设置简短口语、朗读标注和符号转读。只有切换开关时才会发送。",
            "Open a chat or send its first message. Choose brief replies, speech cues and spoken symbols. "
            "Only changing a switch sends a message."))
        self.preferences.setText(tr("  语音设置", "  Voice settings"))
        self.install.setText(tr("  安装与登录", "  Setup && sign-in"))
        self.fold.setToolTip(tr("显示或隐藏会话栏", "Toggle sidebar"))
        self.copy_id.setToolTip(tr("复制会话 ID","Copy session ID"))
        self.entry.setPlaceholderText(tr("也可以在这里输入消息","Type a message instead"))
        self.alternative.setText(tr("切换转写","Alternate"))
        self.alternative.setToolTip(tr("在两种识别结果之间切换，确认后按 Enter 发送。",
                                       "Switch between two transcripts. Press Enter to send the one shown."))
        self.submit.setToolTip(tr("发送   Enter", "Send   Enter"))
        self.preview.setToolTip(tr("试听当前音色","Preview this voice"))
        self.talk.setToolTip(tr("点击交谈，或按住 F8 说话。Esc 可停止。", "Click to talk or hold F8. Press Esc to stop."))
        self.orb.setToolTip(self.talk.toolTip())
        for b in self.messages:
            b.translate()
        if self.rows:
            self.populate(self.rows, self.pages)
        self._sync_labels()

    def _save(self):
        if self.writable:
            try:
                self.cfg.save()
            except OSError as exc:
                self.show_notice(str(exc))
                return False
        return True

    def show_notice(self, text, delay=8000):
        self._notice_id += 1
        token = self._notice_id
        self.last_notice = text
        self.notice.setText(text[:350])
        self.notice.setToolTip(text)
        self.notice.setVisible(bool(text))
        if text and delay:
            QTimer.singleShot(delay, self.notice, lambda: self.notice.hide() if self._notice_id == token else None)

    def toggle_rail(self):
        self.rail.setVisible(not self.rail.isVisible())
        QTimer.singleShot(0, self._sync_labels)

    def language(self):
        from .identity import saved_wake
        self.cfg.language = "zh" if self.cfg.en else "en"
        self.cfg.wake_name = saved_wake(self.cfg.wake_name, self.cfg.en)
        from .theme import translations
        translations(QApplication.instance(),self.cfg.en)
        self._save()
        self.translate()
        self.update_controls()

    def toggle_sound(self):
        self.ctrl.set_auto_speak(not self.cfg.auto_speak)
        if self.cfg.auto_speak and self.warm and not self.ctrl._languages_primed:
            self.ctrl.warm()
        self._save()
        self._sync_labels()

    def change_mode(self, key, enabled):
        setattr(self.cfg, key, enabled)
        self._save()
        self._sync_labels()
        if key == "fast_tier" and enabled:
            self.show_notice(self.tr2("快速已开启。仅为当前请求使用 Fast，可能消耗更多额度。",
                                      "Fast is on. Priority processing may use more credits."))
        elif key == "casual":
            if self.cfg.voice.startswith(("rvc:", "sovits:")):
                self.rewarm_if_needed(force=True)
            self.show_notice(self.tr2("日常对话会尽早开口。简短口语可在“会话规则”中开启。",
                                      "Casual chat starts speaking early. Choose brief replies in Chat rules.") if enabled else
                             self.tr2("工作模式会完整传递任务。", "Work mode sends your full task."), 3500)

    def by_id(self):
        value, ok = QInputDialog.getText(self, self.tr2("打开会话","Open chat"),
                                        self.tr2("输入或粘贴 Codex 会话 ID","Paste the Codex session ID"))
        if ok and value.strip():
            match = re.search(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}", value)
            self.select_session(match.group().lower() if match else value.strip())

    def open_rules(self):
        if not self.guide_button.isEnabled() or not self.ctrl.can_send_guide(self.current):
            return
        if self.rules_dialog:
            self.rules_dialog.raise_()
            return
        from .dialogs import SessionRulesDialog
        dlg = self.rules_dialog = SessionRulesDialog(self)
        def closed():
            self.rules_dialog = None
            dlg.deleteLater()
        dlg.finished.connect(closed)
        dlg.show()

    def change_rule(self, dlg, bit, on):
        tr = self.tr2
        if (dlg is not self.rules_dialog or dlg.sid != self.current or dlg.pending
                or not self.guide_button.isEnabled()):
            dlg.sync()
            return
        try:
            if self.ctrl.send_rule(dlg.sid, bit, on):
                dlg.pending = (bit, on)
                dlg.status.setText(tr("正在更新当前会话…", "Updating this chat…"))
                self.show_notice("")
        except FileNotFoundError as exc:
            dlg.status.setText(tr("指南文件缺失，未发送。", "Guide missing. Nothing sent."))
            dlg.status.setToolTip(str(exc))
        self.update_controls()

    def copy_thread(self):
        if self.current:
            QApplication.clipboard().setText(self.current)
            self.copy_id.setIcon(icon("check",PRIMARY,15))
            QTimer.singleShot(1400, self.copy_id, lambda: self.copy_id.setIcon(icon("copy",MUTED,15)))

    def search_return(self):
        v = self.search.text().strip()
        match = re.search(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}", v)
        if match:
            self.timer.stop()
            self.select_session(match.group().lower())
        else:
            self._search_soon()

    def _search_soon(self):
        self.timer.stop()
        if self.loaded and not self.ctrl.job:
            self.ctrl.refresh(self.search.text().strip())

    def populate(self, rows, page=None, append=False):
        self.pages = page
        if not append:
            self.sessions.clear()
            self.rows = []
        ids = {x["id"] for x in self.rows}
        for data in rows:
            if data["id"] in ids:
                continue
            self.rows.append(data)
            full = data["title"]
            busy = bool(data.get("busy",False))
            prefix = self.tr2("占用中 · ", "In use · ") if busy else ""
            text = self.sessions.fontMetrics().elidedText(prefix + full,Qt.ElideRight,160)
            item = QListWidgetItem(icon("lock" if busy else "turn","#888da3",16), " "+text)
            item.setSizeHint(QSize(0,38))
            item.setData(Qt.UserRole,data["id"])
            hint = full+"\n"+data["id"]+"\n"+data.get("cwd","")
            if busy:
                item.setFlags(item.flags() & ~(Qt.ItemIsEnabled | Qt.ItemIsSelectable))
                hint = self.tr2("其他客户端正占用此会话。释放后点击刷新。\n",
                                "Open in another client. Release it there, then refresh.\n") + hint
            item.setToolTip(hint)
            self.sessions.addItem(item)
            if not busy and data["id"]==self.current:
                self.sessions.setCurrentItem(item)
        self.more.setVisible(bool(page))

    def select_session(self, sid):
        if self.ctrl.job or self.switching or not self.loaded:
            return
        if sid and sid == self.current:
            self.copy_id.setVisible(True)
        self.continue_listening = False
        self.autotimer.stop()
        self.switching = True
        self.show_notice("")
        self.update_controls()
        self.ctrl.select(sid)

    def _ready_chat(self, sid, title, history, folder):
        self.selection_required = False
        self.current, self.title, self.folder = sid, title, folder
        self.cfg.last_thread = sid
        self._save()
        self.switching = False
        self.timing = None
        self.entry.clear()
        self.clear_messages()
        for who, text in history:
            self.add_message(who, text, scroll=False)
        self.sessions.clearSelection()
        for i in range(self.sessions.count()):
            if self.sessions.item(i).data(Qt.UserRole) == sid:
                self.sessions.setCurrentRow(i)
                break
        self.update_controls()
        self.scroll_down()
        QTimer.singleShot(20, self._resize_chat)

    def clear_messages(self):
        for w in self.messages:
            self.flow.removeWidget(w)
            w.deleteLater()
        self.messages.clear()
        self.draft = None

    def add_message(self, who, text, *, scroll=True):
        self.stack.setCurrentIndex(1)
        w = Bubble(who, text, self)
        self.messages.append(w)
        self.flow.insertWidget(self.flow.count()-1, w)
        if who == "agent":
            w.play.setEnabled(not self.ctrl.job and self.warm)
        if scroll:
            self.scroll_down()
        return w

    def scroll_down(self):
        def bottom():
            bar = self.chat.verticalScrollBar()
            bar.setValue(bar.maximum())
            self._follow_latest=True
        QTimer.singleShot(12, self.chat, bottom)

    def _resize_chat(self):
        width = self.chat.viewport().width()
        follow = self._follow_latest
        for w in self.messages:
            w.set_width(width)
        self._sync_labels()
        if follow and self.messages:
            QTimer.singleShot(0, self.chat, self._follow_resize)

    def _follow_resize(self):
        if self._follow_latest:
            bar = self.chat.verticalScrollBar()
            bar.setValue(bar.maximum())

    def _observed_scroll(self, current):
        bar = self.chat.verticalScrollBar()
        self._follow_latest = bar.maximum()-current <= 8

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "chat"):
            QTimer.singleShot(0, self.chat, self._resize_chat)

    def eventFilter(self, obj, e):
        if self.closing:
            return False
        if e.type() == QEvent.Resize and hasattr(self, "chat") and obj is self.chat.viewport():
            QTimer.singleShot(0,self.chat,self._resize_chat)
        if e.type() == QEvent.Resize and obj is getattr(self,"heading",None):
            self._fit_heading()
        if e.type() == QEvent.ApplicationDeactivate and self.holding:
            self.holding = False
            self.stop()
        if e.type() not in (QEvent.KeyPress, QEvent.KeyRelease):
            return False
        if QApplication.activeModalWidget() or QApplication.activeWindow() is not self:
            return False
        if e.key() == Qt.Key_Escape and e.type()==QEvent.KeyPress and (self.ctrl.job or self.continue_listening):
            self.stop()
            return True
        if e.key() != Qt.Key_F8:
            return False
        if e.isAutoRepeat():
            return True
        if e.type() == QEvent.KeyPress and not self.ctrl.job and self.talk.isEnabled():
            self.holding = True
            self.continue_listening = False
            self.ctrl.listen(manual=True)
            self.update_controls()
        elif e.type() == QEvent.KeyRelease and self.holding:
            self.holding = False
            self.ctrl.release()
        return True

    def talk_or_stop(self):
        if self.ctrl.job or self.continue_listening:
            self.stop()
        elif self.talk.isEnabled():
            self.show_notice("")
            self.continue_listening = self.cfg.continuous and not self.cfg.review_input
            if self.continue_listening and self.cfg.listen_ahead:
                self.ctrl.converse()
            else:
                self.ctrl.listen()
            self.update_controls()

    def _sync_tray(self):
        active = self.continue_listening and not self.closing
        if not active:
            if self.tray and self.tray.isVisible():
                self.tray.hide()
            return
        if not self.writable or not self._autostart or not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tr = self.tr2
        if self.tray is None:
            self.tray = QSystemTrayIcon(self.windowIcon(), self)
            self.tray_menu = QMenu(self)
            self.tray_open = self.tray_menu.addAction("", self._restore)
            self.tray_stop = self.tray_menu.addAction("", self.stop)
            self.tray.setContextMenu(self.tray_menu)
            self.tray.activated.connect(self._tray_activated)
        self.tray_open.setText(tr("显示窗口", "Show window"))
        self.tray_stop.setText(tr("停止收音并清空队列", "Stop and clear queue"))
        status = tr("连续收音已开启", "Hands-free on")
        if self.phase == "speaking":
            status = tr("正在朗读，暂停收音", "Speaking · input paused")
        if self.listen_queue:
            status += tr(f" · 排队 {self.listen_queue}", f" · {self.listen_queue} queued")
        self.tray.setToolTip("MayonakaVoice · "+status)
        if not self.tray.isVisible():
            self.tray.show()

    def _tray_activated(self, reason):
        if reason == QSystemTrayIcon.Trigger:
            self._restore()

    def _restore(self):
        self.setWindowState(self.windowState() & ~Qt.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def stop(self):
        self.holding = False
        self.continue_listening = False
        self.listen_queue = 0
        self.autotimer.stop()
        self.ctrl.stop()
        if not self.ctrl.job:
            self.phase = "idle"
        self.update_controls()

    def _autolisten(self):
        if self.continue_listening and not self.ctrl.job and not self.closing:
            self.ctrl.converse() if self.cfg.listen_ahead else self.ctrl.listen()
            self.update_controls()

    def send(self):
        text = self.entry.toPlainText().strip()
        if not self.submit.isEnabled() or not text:
            return
        self.show_notice("")
        self.entry.clear()
        self.ctrl.send_text(text)
        self.update_controls()

    def replay(self, text):
        if not self.ctrl.job and self.warm:
            self.ctrl.preview(text=text)
            self.update_controls()

    def preview_now(self):
        if not self.ctrl.job:
            self.ctrl.preview()
            self.update_controls()

    def picker_preview(self, voice, cfg):
        if not self.ctrl.job:
            self.ctrl.preview(voice=voice, settings=cfg)
            self.update_controls()
            return True
        return False

    def choose(self, cfg):
        parent = QApplication.activeModalWidget() or self
        picker = VoicePicker(parent, cfg, self.picker_preview, self.ctrl.stop)
        self.picker = picker
        ok = picker.exec() == QDialog.Accepted
        self.picker = None
        value = picker.value if ok else None
        picker.deleteLater()
        return value

    def change_voice(self):
        voice = self.choose(self.cfg)
        if voice:
            self.cfg.voice = voice
            self._save()
        self.rewarm_if_needed()

    def rewarm_if_needed(self, force=False):
        if self.ctrl.job:
            self._pending_warm = True
        elif force or self.ctrl._current_voice != self.cfg.voice or self.last_error:
            if self._library_changed:
                self.ctrl.refresh_library(self._bank_changed)
                self._library_changed = self._bank_changed = False
            if self._no_voices:
                self.warm = False
                self.update_controls()
                return
            self.warm = False
            self.last_error = ""
            self.ctrl.warm()
        self.update_controls()

    def configure(self):
        dlg = SettingsDialog(self, self.cfg, self.choose, self.ctrl.audio.post, self.picker_preview, self.ctrl.stop)
        self.settings_dialog = dlg
        ok = dlg.exec() == QDialog.Accepted
        self.settings_dialog = None
        if ok:
            restart_for_gpu = self.cfg.reserve_gpu != dlg.cfg.reserve_gpu
            change_memory = self.cfg.adaptive_memory != dlg.cfg.adaptive_memory
            self.cfg = self.ctrl.settings = dlg.cfg
            saved = self._save()
            if change_memory:
                self.ctrl.change_memory_policy(self.cfg.adaptive_memory)
            if saved and change_memory:
                self.show_notice(self.tr2("模型加载策略已更新。重启 MayonakaVoice 后会重新选择显卡或 CPU。",
                                         "Model loading updated. Restart MayonakaVoice to reselect the GPU or CPU."), 12000)
            elif saved and restart_for_gpu:
                self.show_notice(self.tr2("显卡设置已保存，重启 MayonakaVoice 后生效。",
                                         "GPU preference saved. Restart MayonakaVoice to apply."), 12000)
        dlg.deleteLater()
        self.rewarm_if_needed(force=ok)

    def on_event(self, name, data):
        if self.closing:
            return
        tr = self.tr2
        if name == "level":
            level, speech = data
            self.orb.target = self.small_orb.target = level
            return
        if name == "models":
            self.chat_models = tuple(data)
            if self.settings_dialog:
                self.settings_dialog.set_chat_models(self.chat_models)
            return
        if name == "connected":
            self.connected = True
            self.needs_login = False
            self.connection.setToolTip(("Codex · " + data["mode"]) + "\n" + str(data["version"])[:180])
        elif name == "login_needed":
            self.needs_login = True
            self.connected = False
            self.show_notice(tr("请打开“安装与登录”，使用自己的 ChatGPT 账号登录 Codex。",
                                "Open Setup & sign-in and connect your own ChatGPT account."), 0)
            self.offer_setup()
        elif name == "initialized":
            self.loaded = True
        elif name == "sessions":
            rows, page, append, query = data
            if self.search.text().strip() == query:
                self.populate(rows, page, append)
        elif name == "selected":
            self._ready_chat(*data)
        elif name == "session_busy":
            blocked, previous = data
            self.switching = False
            self.continue_listening = False
            self.autotimer.stop()
            self.current = previous
            self.selection_required = not previous
            for row in self.rows:
                if row["id"] == blocked:
                    row["busy"] = True
            self.populate(self.rows, self.pages)
            if not previous:
                self.title = ""
            else:
                self.sessions.clearSelection()
                for index in range(self.sessions.count()):
                    if self.sessions.item(index).data(Qt.UserRole) == previous:
                        self.sessions.setCurrentRow(index)
                        break
            self.show_notice(tr("会话正被其他客户端占用。请释放后刷新，或另选会话。",
                                "Chat in use. Release it in the other client and refresh, or choose another chat."),0)
        elif name == "attached":
            self.current = self.cfg.last_thread = data["id"]
            self.connection.setToolTip("  ·  ".join(str(data[k]) for k in ("model","effort","tier") if data.get(k)))
            self._save()
            if not self.title:
                self.title = self.last_text[:52] or tr("语音对话", "Voice chat")
        elif name == "fast_unavailable":
            self.show_notice(tr("当前模型不支持快速档。本轮沿用原档位。", "Fast unavailable for this model. Using the existing tier."), 9500)
        elif name == "armed":
            self.show_notice(tr(f"听到了，请在 {data} 秒内开始说。", f"Go ahead within {data} seconds.") if data else
                             tr("已取消，等待下一次呼叫。","Dismissed. Waiting for the next call."), int(data or 3)*1000)
        elif name == "phase":
            self.phase = data
            if data not in ("listening", "hold"):
                self.orb.target = self.small_orb.target = 0.
        elif name == "listen_cycle":
            self.draft = None
            if data == "no_answer":
                self.show_notice(tr("此轮没有最终回复，继续听。","No final answer. Still listening."))
        elif name == "queued":
            self.listen_queue = data
        elif name == "queue_full":
            self.show_notice(tr("已有三句在排队，这句没有发送。", "Three requests queued. This one was skipped."), 6000)
        elif name == "queue_expired":
            self.show_notice(tr(f"已跳过 {data} 句等待超过 45 秒的请求。",
                                f"Skipped {data} requests older than 45 seconds."), 6000)
        elif name == "listen_fault":
            self.show_notice(tr("已停止收音，当前任务会继续。","Input stopped. The current task will continue.")+" "+data, 0)
        elif name == "listen_gap":
            self.show_notice(tr("声音不完整，这句没有发送。请重说。", "Incomplete audio. Please repeat the request."), 5000)
        elif name == "warming":
            self.warm = False
        elif name == "cpu_fallback":
            self.gpu = False
            self.voice.setToolTip("CPU · " + tr("更换音色", "Change voice"))
            self.show_notice(tr("显卡资源不足，已切换到 CPU 朗读。释放资源后可重启 MayonakaVoice。",
                                "GPU unavailable. Using CPU speech. Restart MayonakaVoice to retry the GPU."), 12000)
        elif name == "warm":
            self.gpu = data["cuda"]
            self.warm = data["voice"] == self.cfg.voice
            self.voice.setToolTip(("NVIDIA CUDA" if self.gpu else "CPU") + " · " + tr("更换音色", "Change voice"))
            if self.warm:
                self.last_error = ""
        elif name == "memory_limited":
            self.show_notice(tr("为其他应用留出内存，本次使用 CPU 朗读。可在内存充足时重新启动以启用显卡。",
                                "Using CPU speech to leave memory for other apps. Restart with more memory available to use the GPU."),12000)
        elif name == "speech_deferred":
            self.show_notice(tr("内存紧张，仍可收音。收到回复时重试所选音色，必要时临时用 Windows 语音。",
                                "Listening is available. The selected voice will retry on reply, with Windows speech as a backup."),12000)
        elif name == "system_speech":
            self.show_notice(tr("内存紧张，这次临时用 Windows 语音朗读。下轮会重试所选音色。",
                                "Low memory. Using Windows speech for this reply. Your voice will retry next turn."),12000)
        elif name == "playback_skipped":
            self.show_notice(tr("可用内存或系统语音不足，本轮朗读未完成。下轮会重试。",
                                "Not enough memory or no matching Windows voice. Playback will retry next turn."),12000)
        elif name == "audio_postponed":
            self.warm = False
            self.last_error = tr("内存紧张，已暂停语音加载，空闲时会重试。可以继续打字。",
                                 "Low memory. Voice loading will retry when idle. You can continue typing.")
            self.show_notice(self.last_error, 0)
        elif name == "audio_ready_again":
            self.show_notice(tr("语音已恢复。","Speech is ready again."), 4500)
        elif name == "output_warning":
            self.show_notice(tr("默认设备暂不可用，正使用 Windows 声音映射器。可在“声音”中指定播放设备。",
                                "Using Windows Sound Mapper. Select an output in Audio to choose a device."), 10000)
        elif name == "user":
            self.last_text = data[0]
            self.timing = None
            self.draft = None
            self.add_message("user", data[0])
        elif name == "delta":
            if perf_counter() - self._last_delta < .06:
                return
            self._last_delta = perf_counter()
            self._agent_text(data)
            return
        elif name == "rules_sent":
            from .reading_guide import marker
            sid, mask = data
            key = marker(sid)
            if mask:
                self.cfg.session_rules[key] = mask
            else:
                self.cfg.session_rules.pop(key, None)
            self._save()
        elif name == "answer":
            self._agent_text(data)
            self.draft = None
        elif name == "progress":
            self.chat_state.setText(self.chat_state.fontMetrics().elidedText(data.replace("\n"," "),Qt.ElideRight,max(180,self.chat.width()-36)))
            return
        elif name == "spoken":
            self.talk.setToolTip(data[:260])
        elif name == "native":
            desc = {"ja":tr("日语", "Japanese"), "ko":tr("韩语", "Korean"),
                    "yue":tr("粤语", "Cantonese"),"en":tr("英语","English")}.get(data, data)
            self.show_notice(tr(f"正使用本地{desc}合成音色。", f"Using a local AI voice for {desc}."), 5500)
        elif name == "timing":
            self.timing = data
        elif name == "review":
            self.show_readings(data[0],data[2] if len(data)>2 else "")
            self.show_notice(tr("请核对识别结果，按 Enter 发送。","Check the transcript, then press Enter to send."))
        elif name == "dropped":
            self.show_notice(tr("音频有丢帧，请核对后发送。","Audio dropped some frames. Please review before sending."))
        elif name == "network_error":
            self.loaded = True
            self.switching = False
            self.connected = bool(self.ctrl.codex.rpc and self.ctrl.codex.rpc.alive)
            if not self.ctrl.codex.selected and (self.current or self.cfg.last_thread):
                self.selection_required = True
            self.current = self.ctrl.codex.selected
            self.cfg.last_thread = self.current
            if not self.current:
                self.title = ""
                self.sessions.clearSelection()
            self.show_notice(tr("会话连接失败，刷新后可重试。","Could not open the chat. Refresh to retry.") + "  " + data,0)
        elif name == "audio_error":
            self.last_error = data
            self.warm = False
            self.show_notice(tr("语音加载失败，可切换音色或继续打字。","Voice failed to load. Switch voices or use text.")+"  "+data,0)
        elif name == "request":
            method, params, event, result = data
            if self.rules_dialog:
                self.rules_dialog.accept()
            try:
                result.append(request_answer(self, method, params, self.cfg.en))
            finally:
                event.set()
            return
        elif name == "unsupported":
            self.show_notice(tr("此请求需要在 Codex 客户端中处理。","Handle this request in the Codex client.")+"  "+str(data))
        elif name == "done":
            self._done(*data)
        self.update_controls()

    def _agent_text(self, text):
        if self.draft:
            self.draft.update_text(text)
        else:
            self.draft = self.add_message("agent", text)
        self.scroll_down()

    def _done(self, result, kind, error, serial=None):
        if serial is not None and serial != self.ctrl.serial:
            return  # A rapid click can start the next job before Qt delivers this signal.
        tr = self.tr2
        self.phase = "idle"
        self.holding = False
        self.listen_queue = 0
        self.draft = None
        self.talk.setToolTip(tr("点击交谈，或按住 F8 说话。Esc 可停止。", "Click to talk or hold F8. Press Esc to stop."))
        if self.picker:
            self.picker.finished_playing(error)
        if self.settings_dialog:
            self.settings_dialog.finished_playing(error)
        if kind == "guide" and self.rules_dialog:
            self.rules_dialog.pending = None
            self.rules_dialog.status.setText(
                tr("已发送。请查看会话回复确认。", "Sent. Check the reply in this chat.") if result=="ok" else
                tr("未发送，原设置不变。", "Not sent. Settings are unchanged.") if result=="unsent" else
                tr("请核对会话记录。不会自动重发。", "Check the chat history. No automatic retry."))
        if result in ("ignore","armed","dismiss"):
            self.show_notice(tr(f"本次未发送。请按住 F8 说“{self.cfg.wake_name}”和问题。", f"Nothing sent. Hold F8 and say “{self.cfg.wake_name}” followed by your question."), 5000)
        if result == "unsent" and kind == "guide":
            self.show_notice(tr("未发送会话规则。", "Chat rules not sent. ") + error, 0)
        elif result == "unsent":
            if not self.ctrl.codex.rpc or not self.ctrl.codex.rpc.alive:
                self.connected = False
            if self.messages and self.messages[-1].who == "user" and self.messages[-1].text == self.last_text:
                item = self.messages.pop()
                self.flow.removeWidget(item)
                item.deleteLater()
            draft = self.entry.toPlainText()
            self.entry.setPlainText(self.last_text + ("\n" + draft if draft else ""))
            self.entry.setFocus()
            why = (tr("所选会话正在处理其他任务。", "The selected chat is busy.")
                   if "session is busy" in error else error)
            self.show_notice(tr("未发送，文字已保留在输入框。", "Not sent. Your message is back in the editor.") + " " + why, 0)
        if result == "error":
            if kind in ("listen", "hold", "typed") and not self.ctrl.codex.rpc:
                self.connected = False
            self.show_notice(tr("操作未完成。","Could not complete the action.") + " " + error,0)
        if result == "empty":
            self.show_notice(tr("没有识别到清晰语音，请再试一次。","No clear speech detected. Please try again."),4000)
        if result == "app_timeout":
            self.show_notice(tr("应用持续静音，已停止收音。可在“从应用收音”中选择“一直等待”。",
                                "The app stayed silent. Listening stopped. Select No limit under From app to keep waiting."), 9000)
        if result == "filtered":
            self.show_notice(tr("声音过短或声纹不匹配，本次未发送。","Too short or no voice match. Nothing sent."),4000)
        if result == "profile_error":
            self.show_notice(tr("无法验证声纹，本次未发送。请在语音设置里重新录入或关闭筛选。","Could not verify your voice. Nothing sent. Re-enroll or disable the voice filter in settings."),0)
        if result == "no_answer":
            self.show_notice(tr("此轮没有可朗读的最终回复。","No final text was returned."))
        if result not in ("ok","empty","filtered") or kind != "listen":
            self.continue_listening = False
        if self.continue_listening:
            self.autotimer.start(200)
        if self._pending_warm:
            self._pending_warm = False
            self.rewarm_if_needed(force=True)
        if kind in ("listen","typed","hold") and result=="ok" and not self.continue_listening:
            self.ctrl.refresh(self.search.text().strip())

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.WindowStateChange:
            for name in ("orb", "small_orb"):
                orb = getattr(self, name, None)
                if orb is not None:
                    orb.sync_timer()

    def closeEvent(self, event):
        self.closing = True
        self.continue_listening = False
        self._sync_tray()
        self.autotimer.stop()
        self.timer.stop()
        QApplication.instance().removeEventFilter(self)
        self._save()
        self.ctrl.close()
        event.accept()


    def _fit_heading(self):
        tr = self.tr2
        title = self.title or tr("新对话", "New chat")
        room=max(0,self.heading.contentsRect().width()-4)
        self.heading.setText(self.heading.fontMetrics().elidedText(title,Qt.ElideRight,room))
        self.heading.setToolTip(title+"\n"+self.folder+("\n"+self.current if self.current else ""))

    def _sync_labels(self):
        tr = self.tr2
        self._fit_heading()
        self.copy_id.setVisible(bool(self.current))
        self.voice.setText("  "+(tr("添加声音","Add a voice") if self._no_voices else
                           self.voice.fontMetrics().elidedText(self.cfg.label(), Qt.ElideRight, 285)))
        self.mode.setChecked(self.cfg.casual)
        self.mode.setText(tr("日常对话", "Casual chat") if self.cfg.casual else tr("工作模式","Work mode"))
        self.fast.setChecked(self.cfg.fast_tier)
        self.fast.setText(tr("快速", "Fast"))
        self.respond.setChecked(self.cfg.proactive)
        self.respond.setText(tr("主动应答", "Respond to all") if self.cfg.proactive else
                             self.respond.fontMetrics().elidedText(tr("呼叫 · ", "Call · ")+self.cfg.wake_name, Qt.ElideRight, 165))
        self.respond.setToolTip(tr("关闭后只响应呼叫。可在语音设置中修改名字。", "Turn off to require a wake name. Change it in Voice settings."))
        self.sound.setIcon(icon("speaker" if self.cfg.auto_speak else "mute", MUTED,18))
        self.sound.setToolTip(tr("关闭自动朗读","Mute automatic speech") if self.cfg.auto_speak else tr("开启自动朗读","Enable automatic speech"))
        if self.needs_login:
            self.connection.setText(tr("等待登录","Sign in"))
            restyle(self.connection, "neutral")
        elif self.connected:
            self.connection.setText(tr("●  Codex 已连接","●  Codex online"))
            restyle(self.connection, "connected")
        else:
            self.connection.setText(tr("正在连接…","Connecting…") if not self.loaded else tr("Codex 未连接","Codex offline"))
            restyle(self.connection, "neutral")
        if self.timing:
            info = self.timing
            local = info["local"] / 1000
            codex = info["codex"] / 1000
            what = tr("本地处理","Local") if info["mic"] else tr("朗读启动","Voice start")
            if self.cfg.voice.startswith(("google:", "volc:")):
                what = tr("语音处理","Speech")
            self.foot.setText(f"{what} {local:.2f} s     ·     Codex {codex:.2f} s     ·     {tr('合计','Total')} {local+codex:.2f} s")
            queue = info.get("queue", 0)/1000
            self.foot.setToolTip(tr(f"含收音端点估计和等待上一轮结束的 {queue:.2f} 秒，Codex 单独计时。",
                                    f"Includes the estimated end of speech and {queue:.2f} s waiting for the previous turn. Codex is timed separately."))
        else:
            if self.cfg.voice.startswith(("google:", "volc:")):
                self.foot.setText(tr("云端音色已选用，朗读文字会发给语音服务商", "Spoken text is sent to your selected cloud voice service."))
            else:
                self.foot.setText(tr("语音在本机处理，只将文字发送到 Codex", "Audio stays on this device. Only text is sent to Codex."))
            self.foot.setToolTip("")
        self._render_phase()

    def _render_phase(self):
        tr = self.tr2
        chat = bool(self.messages)
        self.stack.setCurrentIndex(1 if chat else 0)
        self.small_orb.setVisible(chat)
        self.chat_state.setVisible(chat)
        phase = self.phase
        if phase == "idle":
            if self.switching:
                phase = "switching"
            elif not self.warm and not self.last_error and not self._no_voices:
                phase = "warming"
        states = {
          "idle": tr("今天想聊些什么？", "What’s on your mind?"),
          "warming": tr("正在准备本地语音…", "Warming up your voice…"),
          "switching": tr("正在打开会话…", "Opening chat…"),
          "opening": tr("正在连接音频…", "Opening audio…"),
          "listening": tr("我在听", "Listening"),
          "hold": tr("正在听，松开发送", "Listening · release to send"),
          "recognizing": tr("正在识别…", "Transcribing…"),
          "thinking": tr("Codex 正在回复…", "Waiting for Codex…"),
          "synth": tr("正在合成语音…", "Preparing speech…"),
          "speaking": tr("正在朗读", "Speaking"),
          "stopping": tr("正在停止…", "Stopping…"),
        }
        heading = states.get(phase, states["idle"])
        self.big.setText(heading)
        default_tip = self._input_hint()
        desc = {
            "warming": tr("首次加载约需十几秒，你可以先输入文字。", "Loading local models. You can type while you wait."),
            "listening": tr("说完稍作停顿，我会自动发送。", "Pause briefly when you finish to send."),
            "hold": tr("松开 F8 发送，按 Esc 取消。", "Release F8 to send, or press Esc to cancel."),
            "thinking": tr("可以随时按 Esc 打断。", "Press Esc to interrupt."),
        }.get(phase, default_tip if phase=="idle" else "")
        if self.continue_listening and self.cfg.listen_ahead and phase in ("thinking", "synth"):
            desc = tr("仍在听，可以接着说。", "Still listening. Go ahead.")
        if self.listen_queue:
            desc = tr(f"还有 {self.listen_queue} 句待发送，按停止可清空。",
                      f"{self.listen_queue} queued. Stop to clear.")
        if phase == "listening" and self.cfg.review_input:
            desc = tr("说完后可先编辑文字，再确认发送。", "Review and edit the transcript before sending it.")
        if self.cfg.review_input and phase in ("idle", "hold"):
            desc = tr("点击开始或按住 F8，说完先核对文字。", "Click Start or hold F8, then review the transcript.")
            if phase == "hold":
                heading = tr("正在听，松开后核对文字", "Listening · release to review")
                self.big.setText(heading)
        if not self.cfg.proactive and phase in ("idle", "listening", "hold"):
            desc = tr(f"开始对话后，先叫“{self.cfg.wake_name}”，再说问题。", f"Start talking, then say “{self.cfg.wake_name}” before your question.")
            if phase == "listening":
                heading = tr(f"等待呼叫“{self.cfg.wake_name}”", f"Listening for “{self.cfg.wake_name}”")
                self.big.setText(heading)
        routes = []
        if self.cfg.mic.startswith("app|"):
            name = self.cfg.mic.rsplit("|",1)[-1]
            routes.append(tr("收音 · ", "From ") + name)
        if "vb-audio virtual cable" in self.cfg.output.casefold():
            routes.append(tr("朗读 → 虚拟麦克风", "Speech → VB-CABLE"))
        if routes:
            route = "   ·   ".join(routes)
            if phase in ("idle", "opening", "listening", "hold", "speaking"):
                if self.cfg.mic.startswith("app|") and phase != "speaking":
                    route += tr(" · 先核对", " · Review") if self.cfg.review_input else tr(" · 自动发送", " · Auto-send")
                    if phase in ("opening", "listening") and not self.holding:
                        sec = self.cfg.app_wait_seconds
                        route += (tr(f" · 静音 {sec} 秒后停止", f" · Stop after {sec} s of silence") if sec
                                  else tr(" · 一直等待", " · No timeout"))
                desc = route
            self.talk.setToolTip(route)
        else:
            self.talk.setToolTip(tr("点击交谈，或按住 F8 说话。Esc 可停止。", "Click to talk or hold F8. Press Esc to stop."))
        self.tip.setText(desc)
        self.chat_state.setText((desc if phase in ("idle", "opening", "listening", "hold", "speaking") and routes
                                 else desc if self.listen_queue or phase == "idle"
                                 else heading))
        self.orb.set_phase(phase)
        self.small_orb.set_phase(phase)
        busy = self.ctrl.job is not None or self.continue_listening
        if busy:
            self.talk.setText(tr("  停止", "  Stop"))
            self.talk.setIcon(icon("stop", "#b33e5b",18))
            restyle(self.talk,"stop")
        else:
            self.talk.setText(tr("  收听应用","  Listen to app") if self.cfg.mic.startswith("app|") else
                              tr("  开始对话","  Start talking"))
            self.talk.setIcon(icon("mic", "#ffffff",20))
            restyle(self.talk,"talk")

    def _input_hint(self):
        tr = self.tr2
        if self.cfg.continuous and not self.cfg.review_input:
            return tr("点一次开始，切换窗口也能说话。按 Esc 停止。", "Click once to listen in the background. Esc stops.")
        return tr("点击开始说一句，也可按住 F8 说话。", "Click to speak once, or hold F8 to talk.")

    def enable_send(self):
        if self.readings and self.entry.toPlainText() not in self.readings:
            # Discard both once edited, sent, cleared, or switched to another chat.
            self.readings = ()
        self.alternative.setVisible(bool(self.readings))
        self.submit.setEnabled(bool(self.entry.toPlainText().strip()) and self.loaded and not self.needs_login and not self.selection_required and not self.switching and
                               not self.ctrl.job and not self.continue_listening)
        self.alternative.setEnabled(bool(self.readings) and self.submit.isEnabled())

    def update_controls(self):
        busy = self.ctrl.job is not None or self.continue_listening
        self._sync_tray()
        free = not busy and not self.switching
        self.talk.setEnabled(busy or (free and self.warm and self.loaded and not self.needs_login and not self.selection_required))
        for w in (self.sessions, self.search, self.new, self.refresh, self.more, self.open_id):
            w.setEnabled(free and self.loaded)
        self.guide_button.setEnabled(free and self.loaded and self.connected and not self.needs_login
                                     and not self.selection_required and self.ctrl.can_send_guide(self.current))
        if self.rules_dialog:
            if self.rules_dialog.sid != self.current:
                self.rules_dialog.reject()
            else:
                self.rules_dialog.sync()
        for w in (self.preferences, self.voice, self.sound, self.lang, self.respond, self.mode, self.fast, self.install):
            w.setEnabled(free)
        self.preview.setEnabled(free and self.warm)
        self.enable_send()
        for b in self.messages:
            if b.who == "agent":
                b.play.setEnabled(free and self.warm)
        self._sync_labels()
