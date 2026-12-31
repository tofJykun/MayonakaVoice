"""Compact, bilingual settings, voice picker and human confirmations."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import os
import json
from time import perf_counter
from PySide6.QtCore import Qt, QSize, QRectF, QPointF, QTimer, QLocale, QSignalBlocker
from PySide6.QtGui import QColor, QPainter, QPen, QFont
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFormLayout, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton, QSlider,
    QTabWidget, QVBoxLayout, QWidget, QMessageBox, QInputDialog, QScrollArea, QSizePolicy, QFileDialog,
    QDoubleSpinBox)

from .settings import voices, Settings, ROLE_NAMES, SPEAKERS, TTS_HOME, refresh_voices, default_voice
from .settings import PAUSE_MIN_MS, PAUSE_MAX_MS, PAUSE_SUGGESTED_MS, automatic_pause_ms
from . import library, voicepack, colors
from .delivery import STYLES, EFFECTS
from .identity import wake_default
from .visuals import button, icon, label, PRIMARY, MUTED


def line():
    w = QFrame()
    w.setObjectName("line")
    return w


def restyle(w, name):
    w.setObjectName(name)
    w.style().unpolish(w)
    w.style().polish(w)
    w.update()


class Toggle(QCheckBox):
    def __init__(self, text, checked):
        super().__init__(text)
        self.setCursor(Qt.PointingHandCursor)
        self.setChecked(checked)
        self.setFixedHeight(32)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        sidebar = self.property("rail")
        p.setPen(QColor(colors.color("railink" if sidebar else "field")))
        p.drawText(self.rect().adjusted(0,0,-48,0), Qt.AlignVCenter | Qt.AlignLeft, self.text())
        p.setPen(Qt.NoPen)
        role = ("railswitchon" if sidebar else "accent") if self.isChecked() else ("railswitch" if sidebar else "switch")
        track=colors.color(role)
        p.setBrush(QColor(track))
        p.drawRoundedRect(QRectF(self.width()-39,5,38,22),11,11)
        dot=colors.best(track)
        if dot=="#000000":
            dot=colors.legible(colors.mix(colors.color("rail" if sidebar else "canvas"),dot,.56),track,4.55)
        p.setBrush(QColor(dot))
        p.drawEllipse(QPointF(self.width()-(12 if self.isChecked() else 28),16),8,8)
        if self.hasFocus() and self.focusPolicy() != Qt.NoFocus:
            p.setPen(QPen(QColor(colors.color("railmuted" if sidebar else "focus")), 1))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(self.width()-41,3,42,26),13,13)
        p.end()


class PauseControl(QWidget):
    """Keep automatic timing separate from every selectable millisecond value."""
    def __init__(self, cfg, tr):
        super().__init__()
        self.tr2 = tr
        self.casual = cfg.casual
        self.fixed_ms = cfg.silence_ms or PAUSE_SUGGESTED_MS
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(PAUSE_MIN_MS, PAUSE_MAX_MS)
        self.slider.setSingleStep(10)
        self.slider.setPageStep(100)
        self.slider.setMinimumHeight(28)
        self.slider.setAccessibleName(tr("收音等待时间（毫秒）", "End of speech (milliseconds)"))
        self.seconds = QDoubleSpinBox()
        self.seconds.setLocale(QLocale.c())
        self.seconds.setDecimals(3)
        self.seconds.setRange(PAUSE_MIN_MS/1000, PAUSE_MAX_MS/1000)
        self.seconds.setSingleStep(.01)
        self.seconds.setSuffix(tr(" 秒", " s"))
        self.seconds.setButtonSymbols(QDoubleSpinBox.NoButtons)
        self.seconds.setKeyboardTracking(False)
        self.seconds.setAlignment(Qt.AlignCenter)
        self.seconds.setAccessibleName(tr("收音等待时间（秒）", "End of speech (seconds)"))
        self.seconds.setFixedWidth(max(88, self.seconds.sizeHint().width()))
        self.auto = Toggle(tr("自动", "Auto"), cfg.silence_ms == 0)
        self.auto.setAccessibleName(tr("自动判断是否说完", "Detect end of speech automatically"))
        self.auto.setFixedWidth(self.auto.fontMetrics().horizontalAdvance(self.auto.text()) + 51)
        self.auto.setToolTip(tr("根据语句和停顿调整等待时间。关闭后，按手动设置等待。",
                                "Adapt to speech and pauses. Turn off to use your own delay."))
        self.hint = label("", "muted")
        self.hint.setWordWrap(True)
        row = QHBoxLayout(self)
        row.setContentsMargins(0,0,0,0)
        row.setSpacing(12)
        row.addWidget(self.slider, 1)
        row.addWidget(self.seconds)
        row.addWidget(self.auto)
        self.slider.valueChanged.connect(self._choose)
        self.seconds.valueChanged.connect(lambda value: self._choose(round(value*1000)))
        # A typed value may equal the displayed automatic baseline, in which
        # case Qt does not emit valueChanged. It is still a manual choice.
        self._typed = False
        self.seconds.lineEdit().textEdited.connect(self._edited)
        self.seconds.editingFinished.connect(self._commit)
        self.auto.toggled.connect(self._refresh)
        self._refresh()

    def set_casual(self, casual):
        self.casual = casual
        if self.auto.isChecked():
            self._refresh()

    def _choose(self, ms):
        self._typed = False
        self.fixed_ms = ms
        if self.auto.isChecked():
            self.auto.setChecked(False)
        else:
            self._display(ms)

    def _display(self, ms):
        with QSignalBlocker(self.slider), QSignalBlocker(self.seconds):
            self.slider.setValue(ms)
            self.seconds.setValue(ms/1000)

    def _refresh(self):
        tr = self.tr2
        if self.auto.isChecked():
            self._display(automatic_pause_ms(self.casual))
            self.hint.setText(tr("自动模式按语句调整。拖动或输入 0.2–3 秒可手动设置，容易断句时可试 1.2 秒。",
                                 "Auto adapts to speech. Drag or enter 0.2–3 seconds. Try 1.2 s if sentences get cut off."))
        else:
            self._display(self.fixed_ms)
            self.hint.setText(tr("停顿多久算说完？可设 0.2–3 秒。时间越长，越能留出换气时间，发送也越晚。",
                                 "Wait 0.2–3 seconds after speech. Longer waits allow time to breathe and delay sending."))

    def _edited(self):
        self._typed = True

    def _commit(self):
        if self._typed:
            valid = self.seconds.hasAcceptableInput()
            self.seconds.interpretText()
            if valid and self._typed:
                self._choose(round(self.seconds.value()*1000))
            self._typed = False

    def setting(self):
        self._commit()
        return 0 if self.auto.isChecked() else self.fixed_ms


class Combo(QComboBox):
    def __init__(self):
        super().__init__()
        self.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(5)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMaxVisibleItems(13)
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        icon("down", MUTED, 15).paint(p, self.width()-24, (self.height()-16)//2, 16, 16)
        p.end()

    def choose(self, value):
        index = self.findData(value)
        self.setCurrentIndex(max(index, 0))


def choice(values, selected, en):
    box = Combo()
    for key, names in values.items():
        box.addItem(names[int(en)], key)
    box.choose(selected)
    return box


def languages(selected, en):
    return choice({"auto": ("自动选择", "Automatic"), **library.LANGUAGES}, selected, en)


def explanation(text):
    note = label(text, "muted")
    note.setWordWrap(True)
    return note


GROUP_NAMES = {
    "vocaloid": ("虚拟歌手", "Virtual singers"), "kamitsubaki": ("神椿 · CeVIO", "KAMITSUBAKI"),
    "creator": ("其他模拟声线", "AI impressions"), "character": ("角色音色", "Characters"),
    "chinese": ("中文与粤语", "Chinese"), "piper": ("多语言 · Piper", "Piper"),
    "kokoro": ("中英 · Kokoro", "Kokoro"), "fanchen": ("凡尘 · VITS", "Fanchen"),
    "custom": ("我的音色", "My voices"), "google": ("Google", "Google"),
    "editing": ("剪辑与播报", "Narration"),
}


ALIASES = {"miku":"初音ミク", "miku_soft":"初音ミク mellow", "mambo":"マチカネタンホイザ",
           "kobe":"牢大 科比 Kobe Bryant", "teto":"重音テト", "luka":"巡音ルカ",
           "rin":"鏡音リン 铃", "len":"鏡音レン 连", "kafu":"可不 カフ 可不Kafu",
           "sekai":"星界", "rime":"裏命 里命", "coko":"狐子", "haru":"羽累", "una":"音街ウナ"}


class SessionRulesDialog(QDialog):
    """A session-bound preference panel. Programmatic refreshes never send a turn."""
    def __init__(self, window):
        from .reading_guide import RULES
        super().__init__(window)
        self.sid = window.current
        self.en = window.cfg.en
        self.toggles = {}
        self.pending = None
        tr = window.tr2
        self.setWindowTitle(tr("会话规则", "Chat rules"))
        self.setWindowModality(Qt.WindowModal)
        self.setMinimumWidth(492)
        self.resize(536, 480)
        box = QVBoxLayout(self)
        box.setContentsMargins(25,20,25,20)
        box.setSpacing(10)
        box.addWidget(label(self.windowTitle(), "dialogtitle"))
        chat = label("", "field")
        title = window.title or self.sid
        chat.setText(chat.fontMetrics().elidedText(title, Qt.ElideRight, 452))
        chat.setToolTip(self.sid)
        box.addWidget(chat)
        box.addWidget(explanation(tr(
            "每次开关都会立即向这个会话发送一条消息。开启时附本地指南路径，关闭时要求停用。平时不追加提示。",
            "Each change sends one message to this chat. Turning a rule on shares its local guide path. "
            "Turning it off asks the chat to stop. Ordinary turns add no rules.")))
        for rule in RULES:
            box.addWidget(line())
            toggle = Toggle(rule.title[self.en], False)
            self.toggles[rule.bit] = toggle
            toggle.clicked.connect(lambda on, bit=rule.bit: window.change_rule(self, bit, on))
            box.addWidget(toggle)
            box.addWidget(explanation(rule.detail[self.en]))
        box.addStretch()
        bottom = QHBoxLayout()
        self.status = explanation(tr("只记录本机发过的设置。请看会话回复确认。", "Check the reply to confirm the chat could read the guide."))
        bottom.addWidget(self.status,1)
        self.done_button = QPushButton(tr("完成", "Done"))
        self.done_button.setObjectName("primary")
        self.done_button.setMinimumSize(85,36)
        self.done_button.clicked.connect(self.accept)
        bottom.addWidget(self.done_button)
        box.addLayout(bottom)
        self.sync()

    def sync(self):
        from .reading_guide import marker
        win = self.parent()
        state = win.cfg.session_rules.get(marker(self.sid),0)
        for bit, toggle in self.toggles.items():
            toggle.setChecked(self.pending[1] if self.pending and self.pending[0]==bit else bool(state & bit))
            toggle.setEnabled(not self.pending and self.sid == win.current and win.guide_button.isEnabled())


class VoicePicker(QDialog):
    def __init__(self, parent, settings, preview, stop, in_settings=False):
        super().__init__(parent)
        self.setWindowTitle("Voices" if settings.en else "选择声音")
        self.setModal(True)
        self.resize(528, 628)
        self.settings = settings
        self.preview = preview
        self.stop = stop
        self.playing = False
        self.en = settings.en
        self.catalog = {}
        self._aligned = False
        self.value = settings.voice
        tr = self.tr2
        main = QVBoxLayout(self)
        main.setContentsMargins(22,19,22,19)
        main.setSpacing(12)
        title = QHBoxLayout()
        title.addWidget(label(tr("选择声音", "Choose a voice"), "dialogtitle"))
        self.count = label("", "muted")
        title.addWidget(self.count)
        title.addStretch()
        self.open_folder = button("", tr("音色文件夹","Voice folder"), style="light")
        self.open_folder.setToolTip(str(voicepack.folder(TTS_HOME)))
        self.open_folder.clicked.connect(self.browse)
        title.addWidget(self.open_folder)
        self.reload_button = button("refresh", size=16)
        self.reload_button.setToolTip(tr("重新扫描插件", "Rescan plug-ins"))
        self.reload_button.clicked.connect(self.reload)
        title.addWidget(self.reload_button)
        main.addLayout(title)
        filters = QHBoxLayout()
        self.category = Combo()
        filters.addWidget(self.category, 2)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText(tr("搜索中日英文名或编号", "Search names or IDs"))
        self.filter.setClearButtonEnabled(True)
        filters.addWidget(self.filter, 3)
        main.addLayout(filters)
        self.list = QListWidget()
        self.list.setIconSize(QSize(18,18))
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setSpacing(1)
        main.addWidget(self.list, 1)
        second = QHBoxLayout()
        second.addWidget(label(tr("试听语言", "Preview language"), "field"))
        self.preview_language = languages(settings.reading_language, self.en)
        second.addWidget(self.preview_language, 1)
        self.import_btn = button("plus", tr(" 从 WAV 创建", " From WAV"), PRIMARY, 15, "light")
        self.import_btn.clicked.connect(self.import_audio)
        self.import_btn.setEnabled((TTS_HOME / "openvoice/tone_color_extract_model.onnx").is_file())
        second.addWidget(self.import_btn)
        main.addLayout(second)
        self.tip = label("", "muted")
        self.tip.setWordWrap(True)
        self.tip.setMinimumHeight(36)
        main.addWidget(self.tip)
        actions = QHBoxLayout()
        self.play = button("play", tr(" 试听", " Preview"), PRIMARY, 15, "light")
        self.play.setFixedSize(105,36)
        self.apply = button("", tr("选用", "Use voice"), style="primary")
        self.apply.setFixedHeight(37)
        self.cancel = button("",tr("取消", "Cancel"))
        actions.addWidget(self.play)
        actions.addStretch()
        actions.addWidget(self.cancel)
        actions.addWidget(self.apply)
        main.addLayout(actions)
        self.filter.textChanged.connect(self.populate)
        self.category.currentIndexChanged.connect(self.populate)
        self.list.currentItemChanged.connect(self.changed)
        self.list.itemDoubleClicked.connect(lambda _: self.accept())
        self.play.clicked.connect(self.do_preview)
        self.cancel.clicked.connect(self.reject)
        self.apply.clicked.connect(self.accept)
        self.reload()
        self.filter.setFocus()

    def tr2(self, zh, en):
        return en if self.en else zh

    def showEvent(self,event):
        super().showEvent(event)
        if self._aligned or self.list.count()<2:
            return
        self._aligned=True
        self.layout().activate()
        rect=self.list.visualItemRect
        step=rect(self.list.item(1)).top()-rect(self.list.item(0)).top()
        if step>0:
            viewport=self.list.viewport().height()
            delta=viewport%step
            if delta and viewport>4*step:
                self.resize(self.width(),self.height()-delta)

    def browse(self):
        try:
            root = voicepack.folder(TTS_HOME)
            root.mkdir(exist_ok=True, parents=True)
            os.startfile(str(root))
        except OSError as error:
            self.tip.setText(str(error))

    def import_audio(self):
        tr = self.tr2
        path, _ = QFileDialog.getOpenFileName(self, tr("选择有权使用的干净人声", "Choose speech you have permission to use"),
                                              "", "WAV (*.wav)")
        if not path:
            return
        name, ok = QInputDialog.getText(self, tr("本地音色", "Local voice"),
                 tr("给音色命名。请确认你有权使用此录音。\n推荐 5 至 20 秒的独白，无配乐。仅在本机处理。",
                    "Name this voice. Use an authorized recording.\n5–20 s, one speaker, no music. Processed locally."),
                 text=Path(path).stem[:48])
        if ok and name.strip():
            try:
                from .reference import from_wave
                item = from_wave(path, name.strip(), TTS_HOME)
                self.filter.clear()
                self.category.choose("")
                self.value = item.key
                self.reload()
                self.tip.setText(tr("已创建音色文件，标为“近似 / 待验证”。请先试听。", "Saved an approximate, unverified voice. Preview it before applying."))
            except Exception as error:
                QMessageBox.warning(self, "MayonakaVoice", tr("无法导入。请选择清楚的 PCM WAV 录音。\n",
                                     "Import failed. Choose a clear PCM WAV recording.\n") + str(error)[:230])

    def reload(self):
        refresh_voices()
        self.catalog = voices(self.en, services=getattr(self.settings, "cloud_voices", False))
        self.packs, rejected = voicepack.scan(TTS_HOME)
        active = self.category.currentData()
        self.category.blockSignals(True)
        self.category.clear()
        self.category.addItem(self.tr2("所有声音", "All voices"), "")
        groups = [p.meta["group"] for k,p in self.packs.items() if k in self.catalog]
        for key, pair in GROUP_NAMES.items():
            if key in groups:
                self.category.addItem(pair[int(self.en)] + f"  ·  {groups.count(key)}", key)
        self.category.choose(active)
        self.category.blockSignals(False)
        self.populate()
        if rejected:
            self.tip.setText(self.tr2(f"已忽略 {len(rejected)} 个重复或损坏的文件。", f"Skipped {len(rejected)} duplicate or damaged files."))
            self.tip.setToolTip("\n".join(f"{name}   {why}" for name, why in rejected[:8]))

    def populate(self):
        from .provenance import picker_name
        query = "".join(self.filter.text().casefold().split())
        self.list.blockSignals(True)
        self.list.clear()
        chosen = 0
        for k, title in self.catalog.items():
            family, code = k.split(":",1)
            pack = self.packs.get(k)
            if self.category.currentData() and (not pack or pack.meta["group"] != self.category.currentData()):
                continue
            alias = ALIASES.get(code,"")
            if pack:
                alias += " " + pack.meta["zh"] + " " + pack.meta["en"]
            if family == "rvc":
                alias += " " + " ".join(ROLE_NAMES.get(code,()))
            elif family == "kokoro":
                alias += " " + SPEAKERS[int(code)]
            display = picker_name(k, title, self.en, metadata=pack.meta if pack else {})
            if query and query not in "".join((title+" "+k+" "+alias+" "+display).casefold().split()):
                continue
            if k == self.value:
                chosen = self.list.count()
            item = QListWidgetItem(icon("wave", PRIMARY if family in library.CONVERTERS else "#9c9eb5", 17), "  "+display)
            item.setToolTip(title + "\n" + (str(pack.path) if pack else k))
            item.setData(Qt.UserRole, k)
            item.setSizeHint(QSize(0, 36))
            self.list.addItem(item)
        self.list.blockSignals(False)
        self.count.setText(f"{self.list.count()} / {len(self.catalog)}")
        self.list.setCurrentRow(chosen if self.list.count() else -1)
        self.changed()

    def changed(self, *_):
        w = self.list.currentItem()
        self.apply.setEnabled(w is not None)
        self.play.setEnabled(w is not None or self.playing)
        if w:
            self.value = w.data(Qt.UserRole)
        if not w:
            self.tip.setText(self.tr2("没有匹配的声音。可将 .voma 粘贴到音色文件夹。", "No match. Drop a .voma file in the voice folder."))
        elif self.value.startswith("google:translate"):
            self.tip.setText(self.tr2("Google 翻译网页朗读。无需密钥，朗读文字会发给 Google。音色由服务选择，可能限流。",
                                      "Google Translate web audio. No key. Sends text to Google. Voice selection and availability can vary."))
        elif self.value.startswith(("google:", "volc:")):
            self.tip.setText(self.tr2("云端普通话音色。试听和朗读会发送文字，可能计费。其他语言使用本机音色。",
                                      "Cloud Mandarin. Preview and playback send text and may incur costs. Other languages use a local voice."))
        elif self.value.startswith("rvc:mv_"):
            self.tip.setText(self.tr2("近似 / 待验证。本地训练的音色，尚未通过独立盲听。仅供个人试听。",
                                      "Approx. / unverified. Locally adapted voice. Blind listening pending. For personal use."))
        elif self.value.startswith(("openvoice:", "profile:")):
            self.tip.setText(self.tr2("近似 / 待验证。由参考录音提取音色，尚未通过独立原声比对和盲听。仅供个人试听。",
                                      "Approx. / unverified. Based on speech features. Independent comparisons and blind listening are pending. For personal use."))
        elif self.value.startswith("niao:"):
            self.tip.setText(self.tr2("普通话由音节拼接。跨语言使用近似音色，两种方式都待验证。",
                                      "Mandarin uses spliced syllables. Other languages use an approximation. Both are unverified."))
        elif self.value.startswith("yue:"):
            self.tip.setText(self.tr2("粤语合成音色。换语言试听时，会按跨语言设置保留音色。","Cantonese voice. Cross-language mode retains its vocal character where available."))
        elif self.value.startswith("bvp:"):
            self.tip.setText(self.tr2("BertVITS2pp 支持中、英、日、韩语。跨语言效果依音色而异，原声相似度待验证。",
                                      "BertVITS2pp supports Chinese, English, Japanese and Korean. Similarity varies by language and is unverified."))
        elif self.value.startswith("gsv:"):
            self.tip.setText(self.tr2("普通话使用配套的 GPT 和 SoVITS 权重。其他语言使用近似音色。原声相似度待验证。",
                                      "Mandarin uses the paired GPT and SoVITS models. Other languages use an approximation. Similarity is unverified."))
        elif self.value.startswith(("rvc:", "sovits:")):
            self.tip.setText(self.tr2("社区模型，原声相似度待验证。仅供个人试听，首次加载需要几秒。",
                                      "Community model. Similarity is unverified. For personal use. First load takes a few seconds."))
        else:
            self.tip.setText(self.tr2("可换语言试听同一声音。将 .voma 加入音色文件夹或从中删除，列表会自动更新。",
                                      "Try the same voice in another language. Add or remove .voma files to update the list."))

    def do_preview(self):
        if self.playing:
            self.stop()
        else:
            self.playing = True
            self.play.setIcon(icon("stop", PRIMARY, 15))
            self.play.setText(self.tr2(" 停止"," Stop"))
            cfg = deepcopy(self.settings)
            cfg.voice = self.value
            cfg.reading_language = self.preview_language.currentData()
            if self.preview(self.value, cfg) is False:
                self.finished_playing()

    def finished_playing(self, error=""):
        self.playing = False
        self.play.setIcon(icon("play", PRIMARY, 15))
        self.play.setText(self.tr2(" 试听", " Preview"))
        if error:
            self.tip.setText(error[:160])

    def done(self, result):
        if self.playing:
            self.stop()
        super().done(result)


class AppAudioDialog(QDialog):
    """Choose one process or pair a virtual microphone, without changing Windows defaults."""
    def __init__(self, parent, kind):
        super().__init__(parent)
        from . import process_audio
        self.kind = kind
        self.tr2 = tr = parent.tr2
        self.setMinimumWidth(490)
        self.resize(554, 300)
        title = tr("从应用收音", "Listen to an app") if kind == "input" else tr("把朗读发到应用", "Send speech to an app")
        self.setWindowTitle(title)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(13)
        layout.addWidget(label(title, "dialogtitle"))
        self.use = button("", tr("使用此应用", "Use this app"), style="primary")
        if kind == "input":
            layout.addWidget(explanation(tr(
                "只收取所选应用及其子进程的声音。Chrome 的多个标签页可能同时被听到。应用重启后需要重新选择。",
                "Only the selected app and its child processes are captured. Chrome may include several tabs. Select it again if it restarts.")))
            row = QHBoxLayout()
            self.apps = Combo()
            self.apps.currentIndexChanged.connect(lambda *_: self.use.setEnabled(bool(self.apps.currentData())))
            row.addWidget(self.apps, 1)
            self.refresh = button("refresh", tr(" 刷新", " Refresh"), PRIMARY, 16, "light")
            self.refresh.clicked.connect(self.populate)
            row.addWidget(self.refresh)
            layout.addLayout(row)
            self.check = Toggle(tr("发送应用的转写前先核对文字", "Review app audio transcripts before sending"),
                                parent.cfg.review_app)
            layout.addWidget(self.check)
            wait = QHBoxLayout()
            wait.addWidget(label(tr("静音等待上限", "Silence timeout"), "field"))
            self.wait = QSlider(Qt.Horizontal)
            self.wait.setRange(0, 60)
            self.wait.setPageStep(6)
            self.wait.setAccessibleName(tr("应用静音等待上限", "App silence timeout"))
            self.wait.setToolTip(tr("最左端一直等待，其余每格 5 秒，最长 5 分钟。",
                                    "Far left waits indefinitely. Each step adds 5 seconds, up to 5 minutes."))
            self.wait.setValue(parent.cfg.app_wait_seconds // 5)
            self.duration = label("", "field")
            self.duration.setFixedWidth(96)
            self.duration.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.wait.valueChanged.connect(self._show_wait)
            self._show_wait(self.wait.value())
            wait.addWidget(self.wait, 1)
            wait.addWidget(self.duration)
            layout.addLayout(wait)
            layout.addWidget(explanation(tr(
                "点“收听应用”才开始等待。滑到最左端可一直等待，按 Esc 停止。按住 F8 时以松开为准。只对可信内容开启自动发送，视频里的话也可能被当作任务。",
                "Click Listen to app to start. Slide all the way left to wait indefinitely. Esc stops listening. Hold F8 for manual input. Only auto-send trusted content. A video could give Codex instructions.")
                if process_audio.supported() else tr("需要 Windows 11 或内部版本 20348 以上。",
                                                      "Requires Windows build 20348 or later.")))
            layout.addWidget(explanation(tr(
                "同时播放视频时若内存紧张，可在“声音”页开启“根据内存调整软件功能”。",
                "If memory runs low during playback, turn on Adjust speech features to available memory under Audio.")))
            self.populate()
        else:
            from .audio import virtual_cable
            self.tx, self.rx = virtual_cable(parent.endpoints["input"], parent.endpoints["output"])
            ready = bool(self.tx and self.rx)
            layout.addWidget(label(tr("已找到 VB-CABLE", "VB-CABLE is ready") if ready else
                                   tr("未找到完整的 VB-CABLE 设备", "VB-CABLE pair not detected"), "field"))
            layout.addWidget(explanation(tr(
                "1. 在这里选择 CABLE Input，保存设置。朗读和试听都会送到这条线路，扬声器不会同时播放。",
                "1. Use CABLE Input here and save. Speech and previews will go to the cable instead of your speakers.")))
            layout.addWidget(explanation(tr(
                "2. 在微信或腾讯会议中把麦克风设为 CABLE Output。其他监听同一虚拟线的应用也能听到。",
                "2. Set the meeting microphone to CABLE Output. Any other app listening to this cable will hear it.")))
            layout.addWidget(explanation(tr(
                "3. 把会议的扬声器设为耳机或实体音箱，避免对方的声音回传。插拔设备后请核对默认通信设备。",
                "3. Choose headphones or real speakers for meeting playback to avoid echo. Check the default communications device if hardware changes.")))
            if not ready:
                layout.addWidget(explanation(tr(
                    "请先按官网说明安装独立驱动，按需重启电脑，再打开本软件。安装后请核对 Windows 的默认播放与录音设备。",
                    "Install the separate driver from VB-Audio and restart if required. Check the Windows defaults after installation and reopen MayonakaVoice.")))
            site = button("link", tr(" VB-CABLE 官网", " VB-CABLE website"), PRIMARY, 15, "light")
            def website():
                from PySide6.QtCore import QUrl
                from PySide6.QtGui import QDesktopServices
                QDesktopServices.openUrl(QUrl("https://vb-audio.com/Cable/"))
            site.clicked.connect(website)
            self.use.setEnabled(ready)
            self.use.setText(tr("使用 CABLE Input", "Use CABLE Input"))
        layout.addStretch()
        bottom = QHBoxLayout()
        if kind == "output":
            bottom.addWidget(site)
        bottom.addStretch()
        cancel = button("", tr("取消", "Cancel"))
        cancel.clicked.connect(self.reject)
        bottom.addWidget(cancel)
        self.use.clicked.connect(self.accept)
        bottom.addWidget(self.use)
        layout.addLayout(bottom)
        # Word-wrapped labels report a one-line minimum. Reserve the actual height of
        # all lines at the narrowest supported width, including the translated copy.
        self.ensurePolished()
        layout.activate()
        self.setMinimumHeight(max(300, layout.totalHeightForWidth(self.minimumWidth())))

    def _show_wait(self, steps):
        seconds = 5 * steps
        text = self.tr2(f"{seconds} 秒", f"{seconds} s") if seconds else self.tr2("一直等待", "No limit")
        self.duration.setText(text)
        self.wait.setAccessibleDescription(text)

    def populate(self):
        from . import process_audio
        tr = self.tr2
        selected = self.apps.currentData() or self.parent().devices["input"].currentData()
        self.apps.clear()
        targets = process_audio.applications()
        hint = (tr("请选择正在运行的应用", "Select a running app") if targets else
                tr("请先打开应用，再点击刷新", "Open an app and refresh"))
        self.apps.addItem(hint, "")
        for target in targets:
            self.apps.addItem(target.label, target.key)
        self.apps.choose(selected)
        self.use.setEnabled(bool(self.apps.currentData()))


class SettingsDialog(QDialog):
    def __init__(self, parent, cfg, choose_voice, post_audio=None, preview=None, stop=None):
        super().__init__(parent)
        self.cfg = deepcopy(cfg)
        self.choose_voice = choose_voice
        self.post_audio = post_audio
        self.play_preview = preview
        self.stop_preview = stop
        self.previewing = False
        self.enrollment = None
        self.poll = QTimer(self)
        self.poll.setInterval(80)
        self.poll.timeout.connect(self.enroll_tick)
        self.en = cfg.en
        tr = self.tr2
        self.setWindowTitle(tr("语音设置", "Voice settings"))
        self.resize(748, 607)
        top = QVBoxLayout(self)
        top.setContentsMargins(25,20,25,20)
        top.setSpacing(13)
        top.addWidget(label(tr("语音设置","Voice settings"), "dialogtitle"))
        self.tabs = QTabWidget()
        top.addWidget(self.tabs,1)
        self.tabs.addTab(self.audio_tab(), tr("声音","Audio"))
        self.tabs.addTab(self.chat_tab(), tr("对话","Chat"))
        self.tabs.addTab(self.terms_tab(), tr("纠错词典","Words"))
        self.tabs.addTab(self.speaker_tab(), tr("声纹","Voice ID"))
        self.tabs.addTab(self.wake_tab(), tr("呼叫","Wake"))
        self.tabs.addTab(self.habits_tab(), tr("口癖","Phrases"))
        self.tabs.addTab(self.effects_tab(), tr("语气与变声","Effects"))
        from .appearance import Appearance
        self.appearance = Appearance(self)
        self.tabs.addTab(self.appearance, tr("外观","Appearance"))
        self.cloud_page = self.cloud_tab()
        self.tabs.addTab(self.cloud_page, tr("云端","Cloud"))
        bottom = QHBoxLayout()
        self.test = button("play", tr(" 试听设置", " Preview"), PRIMARY, 16, "light")
        self.test.setEnabled(preview is not None)
        self.test.clicked.connect(self.try_preview)
        bottom.addWidget(self.test)
        bottom.addStretch()
        cancel = button("", tr("取消","Cancel"))
        save = button("", tr("保存设置","Save changes"), style="primary")
        self.save_button = save
        cancel.clicked.connect(self.reject)
        save.clicked.connect(self.save_settings)
        bottom.addWidget(cancel)
        bottom.addWidget(save)
        top.addLayout(bottom)

    def tr2(self, zh, en):
        return en if self.en else zh

    def speaker_tab(self):
        tr = self.tr2
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0,14,0,0)
        layout.setSpacing(11)
        self.filter_voice = Toggle(tr("仅发送与我声音相符的语音","Only send speech that matches my voice"), self.cfg.speaker_filter)
        layout.addWidget(self.filter_voice)
        self.sensitivity = Combo()
        for score, title in [(.40,tr("宽松","Relaxed")),(.50,tr("标准","Balanced")),(.60,tr("严格","Strict"))]:
            self.sensitivity.addItem(title, score)
        self.sensitivity.choose(self.cfg.speaker_threshold)
        line1 = QHBoxLayout()
        line1.addWidget(label(tr("匹配要求","Match level"),"field"))
        line1.addWidget(self.sensitivity,1)
        layout.addLayout(line1)
        layout.addWidget(line())
        sample = label(tr("请在安静处用平常的语速读一遍，录音共 6 秒。\n“你好，今天我们来试试语音对话，请记住我的声音。”",
                          "Read at your normal pace in a quiet place for 6 seconds.\n“Hello, let’s try a voice chat today. Please remember my voice.”"),"field")
        sample.setWordWrap(True)
        layout.addWidget(sample)
        buttons = QHBoxLayout()
        self.record = button("mic", "", PRIMARY, 16, "light")
        self.record.clicked.connect(self.enroll_click)
        self.remove_voice = button("",tr("移除声纹","Remove profile"))
        self.remove_voice.clicked.connect(self.forget_voice)
        self.enroll_status = label("", "muted")
        buttons.addWidget(self.record)
        buttons.addWidget(self.remove_voice)
        buttons.addStretch()
        buttons.addWidget(self.enroll_status)
        layout.addLayout(buttons)
        notice = label(tr("默认关闭。保存时只保留由当前 Windows 账户保护的声纹特征，不保存录音。短于 0.65 秒的语音会被忽略。筛选可能出错，不能用于身份验证。",
                          "Off by default. Only a Windows account-protected voice profile is saved. No audio is stored. Clips under 0.65 s are ignored. Matches can be wrong. Do not rely on this for authentication."),"muted")
        notice.setWordWrap(True)
        layout.addWidget(notice)
        layout.addStretch()
        self.refresh_voice()
        return page

    def refresh_voice(self):
        tr = self.tr2
        exists = bool(self.cfg.speaker_profile)
        self.filter_voice.setEnabled(exists)
        self.sensitivity.setEnabled(exists)
        self.remove_voice.setEnabled(exists)
        self.enroll_status.setText(tr("已录入","Enrolled") if exists else tr("尚未录入","No profile"))
        self.record.setText(tr(" 重新录入"," Re-enroll") if exists else tr(" 录入声音"," Enroll voice"))
        self.record.setIcon(icon("mic",PRIMARY,16))
        self.record.setEnabled(self.post_audio is not None)

    def forget_voice(self):
        self.cfg.speaker_profile = ""
        self.filter_voice.setChecked(False)
        self.refresh_voice()

    def enroll_click(self):
        if self.enrollment:
            self.enrollment.cancel.set()
            self.record.setEnabled(False)
            return
        if self.post_audio is None:
            return
        from .speaker import Enrollment
        self.read_audio()
        if self.cfg.mic.startswith("app|"):
            QMessageBox.information(self, "MayonakaVoice", self.tr2(
                "录入声纹前，请在声音页选择实际的麦克风。", "Select a microphone on the Audio tab to enroll your voice."))
            return
        self.enrollment = Enrollment(self.cfg.mic)
        for idx in range(self.tabs.count()):
            self.tabs.setTabEnabled(idx,idx == 3)
        for box in (self.filter_voice,self.remove_voice,self.sensitivity,self.save_button,self.test):
            box.setEnabled(False)
        self.record.setText(self.tr2(" 停止录入"," Cancel recording"))
        self.record.setIcon(icon("stop",PRIMARY,16))
        self.enroll_status.setText(self.tr2("准备中…","Starting…"))
        self.post_audio(self.enrollment.run)
        self.poll.start()

    def enroll_tick(self):
        e = self.enrollment
        if not e:
            return
        tr = self.tr2
        if not e.done.is_set():
            if e.start:
                left = max(0.,e.duration - (perf_counter()-e.start))
                self.enroll_status.setText(tr(f"录音中  {left:.1f} 秒",f"Recording  {left:.1f} s") if left else tr("处理中…","Processing…"))
            return
        self.poll.stop()
        self.enrollment = None
        self.save_button.setEnabled(True)
        self.test.setEnabled(self.play_preview is not None)
        for idx in range(self.tabs.count()):
            self.tabs.setTabEnabled(idx,True)
        if e.profile and not e.cancel.is_set():
            self.cfg.speaker_profile = e.profile
            self.filter_voice.setChecked(True)
        self.refresh_voice()
        if e.cancel.is_set():
            self.enroll_status.setText(tr("已取消","Cancelled"))
        elif e.error:
            self.enroll_status.setText(tr("请重新录入","Try again"))
            why = {"too_short":tr("请连续说话至少两秒。","Speak clearly for at least two seconds."),
                   "overflow":tr("录音发生丢帧，请重试。","Audio dropped frames. Please try again.")}
            QMessageBox.warning(self,"MayonakaVoice",why.get(e.error,e.error[:300]))

    def done(self, result):
        self.poll.stop()
        if result != QDialog.Accepted:
            self.appearance.restore()
        if self.previewing and self.stop_preview:
            self.stop_preview()
        if self.enrollment:
            self.enrollment.cancel.set()
        super().done(result)

    def form(self):
        form = QFormLayout()
        form.setContentsMargins(0,17,0,0)
        form.setVerticalSpacing(13)
        form.setHorizontalSpacing(16)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        form.setLabelAlignment(Qt.AlignVCenter | Qt.AlignLeft)
        return form

    def cloud_tab(self):
        from . import services
        tr = self.tr2
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0,14,0,0)
        layout.setSpacing(9)
        self.cloud_switch = Toggle(tr("允许使用云端音色", "Enable cloud voices"),self.cfg.cloud_voices)
        layout.addWidget(self.cloud_switch)
        note = label(tr("仅当你选用云端音色，试听或朗读时才会将文字传给相应服务商，可能产生费用。麦克风录音留在本机。"
                        "先添加云端 .voma，再到「声音」选择。Google 翻译无需密钥。",
                        "With a cloud voice selected, preview and playback send text to its provider and may incur fees. Audio input stays here. "
                        "Add its .voma file, then select it under Audio. Google Translate needs no key."),"muted")
        note.setWordWrap(True)
        layout.addWidget(note)
        form = self.form()
        form.setContentsMargins(0,4,0,4)
        form.setVerticalSpacing(9)
        layout.addLayout(form)
        self.cloud_fields = {}
        labels = (tr("Google 访问令牌","Google access token"), tr("Google 项目 ID","Google project ID"),
                  tr("火山 2.0 API Key","Volcengine 2.0 API key"),
                  tr("火山经典版 App ID","Volcengine legacy app ID"),
                  tr("火山经典版访问令牌","Volcengine legacy token"))
        for key,title in zip(services.FIELDS,labels):
            entry = QLineEdit()
            entry.setMaxLength(8192)
            entry.setEchoMode(QLineEdit.Password)
            entry.setAccessibleName(title)
            entry.setPlaceholderText(tr("留空保留现值", "Leave blank to keep") if self.cfg.cloud_keys else
                                     tr("仅需填写所用服务", "Only for the service you use"))
            entry.setEnabled(self.cloud_switch.isChecked())
            self.cloud_switch.toggled.connect(entry.setEnabled)
            form.addRow(label(title,"field"),entry)
            self.cloud_fields[key]=entry
        layout.addWidget(line())
        bottom=QHBoxLayout()
        self.clear_cloud=button("",tr("清除凭据","Clear credentials"),style="light")
        self.clear_cloud.clicked.connect(self.forget_cloud)
        bottom.addWidget(self.clear_cloud)
        self.cloud_status=label(tr("凭据由当前 Windows 用户加密保存。","Credentials are protected by your Windows account."),"muted")
        self.cloud_status.setWordWrap(True)
        bottom.addWidget(self.cloud_status,1)
        layout.addLayout(bottom)
        layout.addStretch()
        return page

    def forget_cloud(self):
        self.cfg.cloud_keys=""
        for edit in self.cloud_fields.values():
            edit.clear()
            edit.setPlaceholderText(self.tr2("仅需填写所用服务","Only for the service you use"))
        self.cloud_status.setText(self.tr2("保存设置后生效。取消可撤销。","Save to confirm, or cancel to undo."))

    def read_cloud(self):
        from . import services
        self.cfg.cloud_voices=self.cloud_switch.isChecked()
        if not self.cfg.cloud_voices:
            if services.is_online(self.cfg.voice):
                self.cfg.voice=default_voice()
                self.voice.setText("  "+self.cfg.label())
            return True
        changed={k:e.text().strip() for k,e in self.cloud_fields.items() if e.text().strip()}
        if not changed:
            return True
        try:
            self.cfg.cloud_keys=services.seal({**services.unseal(self.cfg.cloud_keys),**changed})
        except (services.ServiceError,ValueError,OSError):
            self.tabs.setCurrentWidget(self.cloud_page)
            self.cloud_status.setText(self.tr2("请检查输入，或清除旧凭据再重新填写。","Check the entries or clear the previous credentials."))
            return False
        return True

    def audio_tab(self):
        from .audio import devices
        tr = self.tr2
        page = QWidget()
        form = self.form()
        form.setContentsMargins(0,12,0,0)
        form.setVerticalSpacing(8)
        page.setLayout(form)
        self.voice = button("wave", "  "+self.cfg.label(), PRIMARY, 17, "light")
        self.voice.clicked.connect(self.pick)
        self.voice.setMinimumHeight(34)
        form.addRow(label(tr("朗读音色", "Voice"),"field"), self.voice)
        self.reading = languages(self.cfg.reading_language, self.en)
        form.addRow(label(tr("朗读语言", "Read as"), "field"), self.reading)
        self.cross = Toggle(tr("跨语言保留音色（只改变发音，不翻译）", "Keep this voice across languages · no translation"),
                            self.cfg.cross_language)
        form.addRow(self.cross)
        self.speed = self.slider(form, tr("语速","Speed"),75,145,round(self.cfg.speed*100),
                                 lambda n: f"{n/100:.2f} ×")
        self.volume = self.slider(form, tr("音量","Volume"),5,100,self.cfg.volume,lambda n:f"{n}%")
        self.devices, self.endpoints, self.route_buttons = {}, {}, {}
        for kind, title in [("input", tr("声音输入","Input")), ("output", tr("声音输出","Output"))]:
            box = Combo()
            box.addItem(tr("系统默认 · 自动选择", "System default · Auto"), "")
            try:
                infos = devices(kind)
            except Exception:
                infos = []
            self.endpoints[kind] = infos
            for d in infos:
                if "DirectSound" not in d.key:
                    box.addItem(d.name + "  ·  " + d.key.split("|")[0].replace("Windows ", ""), d.key)
                    box.setItemData(box.count()-1, d.name, Qt.ToolTipRole)
            box.view().setMinimumWidth(450)
            selected = self.cfg.mic if kind=="input" else self.cfg.output
            if selected and box.findData(selected) < 0:
                # Never redirect a deliberately selected missing route to a physical endpoint.
                if kind == "input" and selected.startswith("app|"):
                    box.addItem(tr("应用 · ", "App · ") + selected.rsplit("|",1)[-1], selected)
                else:
                    box.addItem(tr("设备不可用 · ", "Unavailable · ") + selected.partition("|")[-1], selected)
            box.choose(selected)
            self.devices[kind] = box
            row = QHBoxLayout()
            row.setSpacing(8)
            row.addWidget(box, 1)
            text = tr("从应用收音…", "From app…") if kind == "input" else tr("发到应用…", "To app…")
            route = self.route_buttons[kind] = button("link", " "+text, PRIMARY, 15, "light")
            route.setMinimumWidth(134)
            route.clicked.connect(lambda checked=False, route_kind=kind: self.route_app(route_kind))
            row.addWidget(route)
            form.addRow(label(title, "field"), row)
        self.pause = PauseControl(self.cfg, tr)
        form.addRow(label(tr("收音等待时间", "End of speech"), "field"), self.pause)
        form.addRow(self.pause.hint)
        self.reserve_gpu = Toggle(tr("为游戏留出显卡 · 重启软件后用 CPU 处理语音",
                                     "Reserve GPU for games · use CPU speech after restart"),
                                  self.cfg.reserve_gpu)
        self.reserve_gpu.setToolTip(tr("不加载 CUDA，按需加载额外语种。部分声音的响应会变慢。",
                                       "Skip CUDA and load extra languages on demand. Some voices may respond more slowly."))
        form.addRow(self.reserve_gpu)
        self.adaptive_memory = Toggle(tr("根据内存调整软件功能", "Adjust speech features to available memory"),
                                      self.cfg.adaptive_memory)
        self.adaptive_memory.setToolTip(tr(
            "关闭时不按内存余量限制 GPU、双路识别和模型加载。开启后优先保留当前音色，内存紧张时可用本机 Windows 语音应急。",
            "Off removes memory thresholds for GPU use, dual recognition and model loading. "
            "On prioritizes the selected voice and can use offline Windows speech if memory runs low."))
        form.addRow(self.adaptive_memory)
        self.memory_hint = label("", "muted")
        self.memory_hint.setWordWrap(True)
        form.addRow(self.memory_hint)
        self.adaptive_memory.toggled.connect(self._memory_hint)
        self.reserve_gpu.toggled.connect(self._memory_hint)
        self._memory_hint()
        return page

    def _memory_hint(self):
        tr = self.tr2
        if self.adaptive_memory.isChecked() and self.reserve_gpu.isChecked():
            note = tr("语音只用 CPU。优先预热当前音色，内存紧张时可用 Windows 语音。",
                      "CPU only. Keeps your voice warm when possible, with Windows speech as a backup.")
        elif self.adaptive_memory.isChecked():
            note = tr("自动选择 GPU 或 CPU。优先预热当前音色，内存紧张时可用 Windows 语音。",
                      "Auto GPU or CPU. Keeps your voice warm when possible, with Windows speech as a backup.")
        elif self.reserve_gpu.isChecked():
            note = tr("游戏设置优先使用 CPU，额外语种按需加载。内存余量不限制模型加载。",
                      "CPU only. Extra languages load on demand, with no memory checks.")
        else:
            note = tr("优先使用可用的 GPU 并预加载语音模型，内存占用可能增加。",
                      "Use the GPU if available. Preloading can use more memory.")
        self.memory_hint.setText(note + tr("切换 GPU 需重启软件。", " Restart to change GPU use."))

    def route_app(self, kind):
        dlg = AppAudioDialog(self, kind)
        if dlg.exec() == QDialog.Accepted:
            box = self.devices[kind]
            if kind == "input":
                key = dlg.apps.currentData()
                if key:
                    self.cfg.review_app = dlg.check.isChecked()
                    self.cfg.app_wait_seconds = dlg.wait.value() * 5
                    for i in reversed(range(box.count())):
                        if box.itemData(i).startswith("app|"):
                            box.removeItem(i)
                    box.addItem(self.tr2("应用 · ", "App · ") + dlg.apps.currentText(), key)
                    box.choose(key)
            elif dlg.tx and dlg.rx:
                box.choose(dlg.tx.key)
        dlg.deleteLater()

    def slider(self, form, name, low, high, value, formatter):
        row = QHBoxLayout()
        slider = QSlider(Qt.Horizontal)
        slider.setRange(low, high)
        slider.setValue(value)
        slider.setMinimumHeight(28)
        field = label(formatter(value), "field")
        field.setFixedWidth(66)
        field.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        slider.valueChanged.connect(lambda n: field.setText(formatter(n)))
        row.addWidget(slider,1)
        row.addWidget(field)
        form.addRow(label(name,"field"), row)
        return slider

    def pick(self):
        if not self.read_cloud():
            return
        self.read_audio()
        value = self.choose_voice(self.cfg)
        if value:
            self.cfg.voice = value
            self.voice.setText("  "+self.cfg.label())

    def chat_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0,14,0,0)
        layout.setSpacing(8)
        tr = self.tr2
        self.switches = {}
        for k, text in [
            ("casual", tr("日常对话 · 自动模式下更快收音，尽早开口", "Casual chat · shorter automatic pauses and earlier replies")),
            ("fast_tier", tr("快速 · 仅为本次请求使用 Codex Fast", "Fast · request priority processing for individual turns")),
            ("continuous", tr("连续收音 · 点一次开始，切到后台也能听", "Hands-free · keep listening in the background")),
            ("listen_ahead", tr("等待答复时也收音 · 最多排队三句", "Listen while waiting · queue up to 3 requests")),
            ("review", tr("先核对转写，再手动发送", "Review transcription before sending")),
            ("auto_speak", tr("自动朗读 Codex 的回复", "Read Codex replies aloud")),
            ("full", tr("朗读较长回复", "Read longer answers"))]:
            sw = Toggle(text, getattr(self.cfg, k))
            self.switches[k] = sw
            layout.addWidget(sw)
        def sync_input():
            review = self.switches["review"].isChecked()
            self.switches["continuous"].setEnabled(not review)
            self.switches["listen_ahead"].setEnabled(not review and self.switches["continuous"].isChecked())
        self.switches["review"].toggled.connect(sync_input)
        self.switches["casual"].toggled.connect(self.pause.set_casual)
        self.switches["continuous"].toggled.connect(sync_input)
        sync_input()
        row = QHBoxLayout()
        row.addWidget(label(tr("新建日常对话的模型", "Model for new casual chats"), "field"))
        self.chat_model = Combo()
        self.set_chat_models(getattr(self.parent(), "chat_models", ()))
        row.addWidget(self.chat_model, 1)
        layout.addLayout(row)
        layout.addWidget(line())
        hint = label(tr("已有会话始终沿用原模型。工作模式完整传递任务。快速默认关闭，打开后可能消耗更多额度。",
                        "Existing chats keep their model. Work mode sends the full task. Fast is off by default and may cost more."),"muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        note = label(tr("点击开始后才收音。朗读和审批时暂停。核对模式逐句确认。按停止清空排队内容。",
                        "Click Start to listen. Playback and approvals pause input. Review is one turn at a time. Stop clears the queue."),"muted")
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch()
        return page

    def set_chat_models(self, models):
        box = self.chat_model
        selected = box.currentData() if box.count() else self.cfg.casual_model
        box.clear()
        box.addItem(self.tr2("沿用 Codex 默认模型", "Use Codex default"), "")
        for model in models:
            box.addItem(model, model)
        if selected and selected not in models:
            box.addItem(selected + self.tr2(" · 暂不可用", " · Unavailable"), selected)
        box.choose(selected)

    def wake_tab(self):
        tr = self.tr2
        page = QWidget()
        form = self.form()
        page.setLayout(form)
        self.proactive = Toggle(tr("主动应答 · 把听到的每段有效语音都交给会话", "Respond to all speech while listening"), self.cfg.proactive)
        form.addRow(self.proactive)
        form.addRow(explanation(tr("关闭后，只发送明确呼叫时说的内容。呼叫判断在本机完成，键盘输入始终直接发送。",
                    "Turn this off to respond only when addressed. Wake detection runs locally. Typed messages always go through.")))
        form.addRow(line())
        self.wake_name = QLineEdit(self.cfg.wake_name)
        self.wake_name.setMaxLength(32)
        form.addRow(label(tr("呼叫名字", "Wake name"), "field"), self.wake_name)
        self.wake_aliases = QLineEdit(self.cfg.wake_aliases)
        self.wake_aliases.setMaxLength(256)
        self.wake_aliases.setPlaceholderText(tr("例如 小夜、晓夜，多个别名用逗号分隔", "For example, Xiao Ye, Mayonaka"))
        form.addRow(label(tr("别名与同音词", "Aliases"), "field"), self.wake_aliases)
        self.wake_match = Combo()
        self.wake_match.setAccessibleName(tr("呼叫匹配", "Wake matching"))
        for mode, title in (
                ("exact", tr("精确 · 名字和自填别名", "Exact · name and custom aliases")),
                ("balanced", tr("标准 · 结合上下文判断同音词", "Balanced · check context for similar names")),
                ("phonetic", tr("同音 · 匹配完整拼音，忽略声调", "Phonetic · match Mandarin syllables without tones")),
                ("relaxed", tr("宽松 · 也接受多音字和名字内的逗号", "Relaxed · allow other readings and split names"))):
            self.wake_match.addItem(title, mode)
        self.wake_match.choose(self.cfg.wake_match)
        form.addRow(label(tr("呼叫匹配", "Wake matching"), "field"), self.wake_match)
        self.match_hint = explanation("")
        form.addRow(self.match_hint)
        self.wake_seconds = self.slider(form, tr("呼叫后等待", "Wait for speech"), 2, 12,
                                         self.cfg.wake_seconds, lambda n: f"{n} s")
        self.example = explanation("")
        form.addRow(self.example)
        self.wake_name.textChanged.connect(self.wake_hint)
        self.wake_match.currentIndexChanged.connect(self.wake_hint)
        self.proactive.toggled.connect(self.wake_hint)
        self.wake_hint()
        return page

    def wake_hint(self):
        name = self.wake_name.text().strip() or wake_default(self.cfg.en)
        for widget in (self.wake_name, self.wake_aliases, self.wake_match, self.wake_seconds):
            widget.setEnabled(not self.proactive.isChecked())
        tr = self.tr2
        if self.proactive.isChecked():
            hint = tr("关闭上方的“主动应答”后，可以选择呼叫匹配程度。",
                      "Turn off “Respond to all speech” above to choose how closely the name must match.")
        else:
            hint = {
                "exact": tr("只看首选转写中的名字和自填别名。适合多人交谈或容易误触时。",
                            "Only your name and explicit aliases in the main transcript. Useful in shared rooms."),
                "balanced": tr("同音词通常需要问候、停顿或明确请求。适合减少误触。",
                               "Most sound-alikes need a greeting, a pause or a clear request."),
                "phonetic": tr("只喊名字也可以。例如“晓夜”会匹配“宵夜”“咲夜”“小叶”。只在开头或问候后判断。",
                               "A name alone works. 晓夜, 宵夜, 咲夜 and 小叶 all match at the start or after a greeting."),
                "relaxed": tr("包括同音匹配，也尝试多音字的其他读法和“小，叶”这样的断开写法。更容易误触。",
                              "Also tries other readings and names split by a comma, such as 小，叶. More false calls are possible.")
            }[self.wake_match.currentData()]
        self.match_hint.setText(hint)
        self.example.setText(self.tr2(f"例如“{name}，今天几号？”也可以先叫“{name}”，稍停再问。说“算了”可取消等待。提及别人叫这个名字通常不会触发。",
                              f"Try “{name}, what day is it?” Or call “{name}”, pause, then ask. Say “cancel” to dismiss. Most indirect mentions are ignored."))

    def habits_tab(self):
        tr = self.tr2
        page = QWidget()
        form = self.form()
        page.setLayout(form)
        self.habits = Toggle(tr("启用口癖 · 只修改朗读内容", "Customize spoken wording only"), self.cfg.habits)
        form.addRow(self.habits)
        self.habit_fields = {}
        for key, title, example in [
                ("prefix", tr("开头", "Start"),tr("比如 好的，", "For example, Sure,")),
                ("sentence_suffix", tr("每句话结尾", "Each sentence"),tr("比如 呀", "For example, friend")),
                ("suffix", tr("整段结尾", "End"),tr("比如 还有别的事吗？", "For example, Anything else?"))]:
            field = QLineEdit(getattr(self.cfg, key))
            field.setMaxLength(32 if key == "sentence_suffix" else 64)
            field.setPlaceholderText(example)
            form.addRow(label(title, "field"), field)
            self.habit_fields[key] = field
        self.replacements = QPlainTextEdit()
        self.replacements.setMinimumHeight(82)
        self.replacements.setMaximumHeight(118)
        self.replacements.setPlaceholderText(tr("我 = 本喵\n你好 = 早上好", "hello = hi\npercent = per cent"))
        self.replacements.setPlainText("\n".join(f"{k} = {v}" for k,v in self.cfg.replacements.items()))
        form.addRow(label(tr("朗读时替换", "Replace"),"field"), self.replacements)
        form.addRow(explanation(tr("每行一组“原文 = 新词”，最多 80 组。留空等号右侧即可省略原文。先替换，再加句尾和首尾。",
                                    "Use one original = replacement per line, up to 80. Leave the right side blank to omit a term. Replacements run before additions.")))
        return page

    def effects_tab(self):
        tr = self.tr2
        page = QWidget()
        form = self.form()
        page.setLayout(form)
        self.prosody = Toggle(tr("按语意调整语速、重音和句尾起伏", "Adjust pace, emphasis and intonation"), self.cfg.prosody)
        form.addRow(self.prosody)
        self.tone = choice(STYLES, self.cfg.tone, self.en)
        self.tone.setEnabled(self.cfg.prosody)
        self.prosody.toggled.connect(self.tone.setEnabled)
        form.addRow(label(tr("语气", "Tone"), "field"), self.tone)
        self.phrase_flow = Toggle(tr("连贯朗读（实验）", "Connected speech (experimental)"), self.cfg.phrase_flow)
        form.addRow(self.phrase_flow)
        form.addRow(explanation(tr("中文尽量按短语连读，首句可能稍慢。此开关只调节本地朗读。需要会话提示时，在“会话规则”中开启“朗读标注”。",
                                    "Keep Mandarin phrases together locally. Speech may start later. "
                                    "For guidance from the chat, enable Speech cues under Chat rules.")))
        form.addRow(line())
        self.changer = Toggle(tr("启用变声器", "Voice effects"), self.cfg.changer)
        form.addRow(self.changer)
        self.effect = choice(EFFECTS, self.cfg.effect, self.en)
        form.addRow(label(tr("预设", "Preset"), "field"), self.effect)
        self.pitch = self.slider(form, tr("音高", "Pitch"), -8, 8, self.cfg.pitch,
                                 lambda n: f"{n:+d} " + tr("半音", "st"))
        self.formant = self.slider(form, tr("共振峰", "Formants"), 78, 125, self.cfg.formant, lambda n: f"{n}%")
        form.addRow(explanation(tr("共振峰较高，声音通常更轻亮。变声只作用于朗读。可试听当前调整，再决定是否保存。",
                                    "Higher formants usually sound lighter. Effects apply only to playback. Preview the changes before saving.")))
        for widget in (self.pitch, self.effect, self.formant):
            widget.setEnabled(self.cfg.changer)
            self.changer.toggled.connect(widget.setEnabled)
        return page

    def read_delivery(self):
        cfg = self.cfg
        cfg.proactive = self.proactive.isChecked()
        cfg.wake_name = self.wake_name.text().strip() or wake_default(cfg.en)
        cfg.wake_aliases = self.wake_aliases.text().strip()
        cfg.wake_match = self.wake_match.currentData()
        cfg.wake_seconds = self.wake_seconds.value()
        cfg.habits = self.habits.isChecked()
        for key, field in self.habit_fields.items():
            setattr(cfg, key, field.text())
        rules = {}
        for row in self.replacements.toPlainText().splitlines():
            if not row.strip():
                continue
            before, sep, after = row.partition("=")
            before, after = before.strip(), after.strip()
            if not sep or not before or len(before) > 64 or len(after) > 96 or len(rules) >= 80:
                self.tabs.setCurrentIndex(5)
                QMessageBox.warning(self, "MayonakaVoice", self.tr2("每行填写“原文 = 新词”。最多 80 组，每组左右最多 64、96 字。",
                                    "Use original = replacement. Limit 80 rules, 64 and 96 characters per side."))
                return False
            rules[before] = after
        cfg.replacements = rules
        cfg.prosody = self.prosody.isChecked()
        cfg.phrase_flow = self.phrase_flow.isChecked()
        cfg.tone = self.tone.currentData()
        cfg.changer = self.changer.isChecked()
        cfg.effect = self.effect.currentData()
        cfg.pitch = self.pitch.value()
        cfg.formant = self.formant.value()
        return True

    def try_preview(self):
        if self.previewing:
            if self.stop_preview:
                self.stop_preview()
            return
        self.read_audio()
        if not self.read_cloud() or not self.read_delivery() or not self.play_preview:
            return
        if self.play_preview(self.cfg.voice, self.cfg):
            self.previewing = True
            self.test.setText(self.tr2(" 停止试听", " Stop"))
            self.test.setIcon(icon("stop", PRIMARY, 16))
            self.voice.setEnabled(False)
            self.record.setEnabled(False)

    def finished_playing(self, error=""):
        if not self.previewing:
            return
        self.previewing = False
        self.test.setText(self.tr2(" 试听设置", " Preview"))
        self.test.setIcon(icon("play", PRIMARY, 16))
        self.voice.setEnabled(True)
        self.refresh_voice()
        if error:
            QMessageBox.warning(self, "MayonakaVoice", error[:300])

    def terms_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0,16,0,0)
        layout.setSpacing(12)
        tr = self.tr2
        msg = label(tr("每行写一组“识别结果 = 正确写法”。只对语音输入生效，发送前自动替换。",
                        "One correction per line, in the form heard = intended. Only microphone transcripts are changed."),"muted")
        msg.setWordWrap(True)
        layout.addWidget(msg)
        self.terms = QPlainTextEdit()
        self.terms.setPlaceholderText("派森 = Python\n扣得克斯 = Codex")
        self.terms.setPlainText("\n".join(f"{k} = {v}" for k,v in self.cfg.glossary.items()))
        layout.addWidget(self.terms,1)
        return page

    def read_audio(self):
        self.cfg.reading_language = self.reading.currentData()
        self.cfg.cross_language = self.cross.isChecked()
        self.cfg.speed = self.speed.value()/100.
        self.cfg.volume = self.volume.value()
        self.cfg.silence_ms = self.pause.setting()
        self.cfg.reserve_gpu = self.reserve_gpu.isChecked()
        self.cfg.adaptive_memory = self.adaptive_memory.isChecked()
        self.cfg.mic = self.devices["input"].currentData()
        self.cfg.output = self.devices["output"].currentData()

    def save_settings(self):
        if self.enrollment or not self.read_delivery() or not self.appearance.validate() or not self.read_cloud():
            return
        self.read_audio()
        self.cfg.casual_model = self.chat_model.currentData()
        self.cfg.speaker_filter = bool(self.cfg.speaker_profile and self.filter_voice.isChecked())
        self.cfg.speaker_threshold = self.sensitivity.currentData()
        for k, w in self.switches.items():
            setattr(self.cfg, k, w.isChecked())
        terms = {}
        for s in self.terms.toPlainText().splitlines():
            if not s.strip():
                continue
            before, sep, after = s.partition("=")
            if not sep or not before.strip():
                self.tabs.setCurrentIndex(2)
                QMessageBox.warning(self, "MayonakaVoice", self.tr2("请按“原词 = 新词”填写每一行。", "Use heard = intended on every line."))
                return
            terms[before.strip()] = after.strip()
        self.cfg.glossary = terms
        self.accept()


def request_answer(parent, method, params, en):
    """Grant only one explicit action, never a session-wide policy change."""
    tr = lambda zh, eng: eng if en else zh
    if method == "item/tool/requestUserInput":
        answers = {}
        for q in params.get("questions", []):
            options = [v["label"] for v in (q.get("options") or [])]
            title = q.get("header") or "Codex"
            if options:
                value, ok = QInputDialog.getItem(parent, title, q["question"], options, 0, q.get("isOther", False))
            else:
                echo = QLineEdit.Password if q.get("isSecret") else QLineEdit.Normal
                value, ok = QInputDialog.getText(parent, title, q["question"], echo)
            if ok:
                answers[q["id"]] = {"answers": [value]}
        return {"answers": answers}
    title = tr("Codex 请求本次授权", "Codex requests approval")
    desc = "\n\n".join(str(params.get(k) or "") for k in ("reason", "command", "cwd", "grantRoot") if params.get(k))
    if not desc or (method == "item/fileChange/requestApproval" and not params.get("grantRoot")):
        desc = tr("操作详情请在 Codex 中核对。", "Check the action details in Codex.") + "\n\n" + json.dumps(params,ensure_ascii=False,indent=2)
    msg = QMessageBox(parent)
    msg.setWindowTitle("MayonakaVoice")
    msg.setTextFormat(Qt.PlainText)
    msg.setText(title)
    msg.setInformativeText(desc[:2400])
    if len(desc)>2400:
        msg.setDetailedText(desc)
    yes = msg.addButton(tr("仅允许本次", "Allow once"), QMessageBox.AcceptRole)
    no = msg.addButton(tr("拒绝", "Decline"), QMessageBox.RejectRole)
    msg.setDefaultButton(no)
    msg.exec()
    return {"decision": "accept" if msg.clickedButton() is yes else "decline"}
