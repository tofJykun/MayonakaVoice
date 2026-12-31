"""Bilingual local dependency check and sign-in through the selected Codex executable."""
from __future__ import annotations

import os
from pathlib import Path
import threading

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QLineEdit,
                               QFileDialog, QMessageBox, QProgressBar, QCheckBox)

from . import dependencies as deps, paths, voicepack, components
from .codex import Codex
from .dialogs import explanation, line
from .visuals import button, label, PRIMARY


class SetupDialog(QDialog):
    def __init__(self, parent, en=False, *, signed_in=False):
        super().__init__(parent)
        self.en = en
        self.cancelled = threading.Event()
        self.completed = threading.Event()
        self.session_ready = signed_in
        self.model_changes = False
        self.restart_needed = False
        self.connection_changes = False
        self._outcome = False
        self._error = ""
        self._worker = None
        self._timer = QTimer(self)
        self._timer.setInterval(140)
        self._timer.timeout.connect(self._check_login)
        tr = self.tr2
        self.setWindowTitle(tr("安装与登录", "Setup & sign-in"))
        self.resize(666, 532)
        top = QVBoxLayout(self)
        top.setContentsMargins(25,21,25,20)
        top.setSpacing(12)
        title = QHBoxLayout()
        title.addWidget(label(tr("安装与登录", "Setup & sign-in"), "dialogtitle"))
        title.addStretch()
        refresh = button("refresh", tr(" 检测依赖", " Check installation"), PRIMARY, 15, "light")
        refresh.clicked.connect(self.check)
        title.addWidget(refresh)
        top.addLayout(title)
        self.summary = explanation("")
        self.summary.setTextInteractionFlags(Qt.TextSelectableByMouse)
        top.addWidget(self.summary)
        self.fields = {}
        form = QFormLayout()
        form.setVerticalSpacing(9)
        form.setHorizontalSpacing(15)
        self.original = paths.Installation.read()
        detected = paths.find_codex(self.original)
        for key, title, current in [
                ("codex", "Codex CLI", detected or self.original.codex),
                ("workspace", tr("新会话目录", "New chats in"), paths.WORKSPACE),
                ("asr", tr("语音识别", "Speech input"), paths.ASR_HOME),
                ("tts", tr("语音合成", "Speech output"), paths.TTS_HOME)]:
            row = QHBoxLayout()
            field = QLineEdit(str(current))
            field.setCursorPosition(0)
            field.setToolTip(str(current))
            field.textChanged.connect(self.changed)
            field.setClearButtonEnabled(True)
            self.fields[key] = field
            row.addWidget(field, 1)
            pick = button("folder", size=17, style="light")
            pick.setFixedSize(37,34)
            pick.setToolTip(tr("手动选择", "Browse"))
            pick.clicked.connect(lambda _, k=key: self.browse(k))
            row.addWidget(pick)
            form.addRow(label(title,"field"), row)
        top.addLayout(form)
        self.initial = self.values()
        self.detail = explanation("")
        self.detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        top.addWidget(self.detail)
        row = QHBoxLayout()
        self.install = button("folder", tr(" 完整安装与校验", " Install and verify"), PRIMARY, 16, "light")
        self.install.clicked.connect(self.open_components)
        row.addWidget(self.install)
        self.extras = explanation("")
        row.addWidget(self.extras,1)
        top.addLayout(row)
        top.addWidget(line())
        self.status = label("", "field")
        self.status.setWordWrap(True)
        top.addWidget(self.status)
        row = QHBoxLayout()
        self.login = button("globe", tr(" 用 ChatGPT 登录", " Sign in with ChatGPT"), PRIMARY, 16, "light")
        self.login.clicked.connect(self.start_login)
        row.addWidget(self.login)
        guide = button("link", tr(" 安装 Codex 指南", " Install Codex"), size=15)
        guide.clicked.connect(lambda: os.startfile("https://developers.openai.com/codex/cli/"))
        row.addWidget(guide)
        row.addStretch()
        top.addLayout(row)
        top.addWidget(explanation(tr("登录由 Codex 和系统浏览器完成。MayonakaVoice 不接收密码，也不把账号凭据写入软件目录。更改模型路径后自动重启。",
            "Codex handles sign-in in your browser. MayonakaVoice never asks for a password or stores account credentials. Changing model folders restarts the app.")))
        top.addStretch()
        row = QHBoxLayout()
        row.addStretch()
        cancel = button("", tr("关闭", "Close"))
        cancel.clicked.connect(self.reject)
        self.apply = button("", tr("保存并连接", "Save and connect"), style="primary")
        self.apply.clicked.connect(self.save)
        row.addWidget(cancel)
        row.addWidget(self.apply)
        top.addLayout(row)
        self.check()
        self.set_login_state()

    def tr2(self, zh, en):
        return en if self.en else zh

    def values(self):
        return {k: f.text().strip().strip('"') for k,f in self.fields.items()}

    def set_login_state(self):
        self.status.setText(self.tr2("Codex 已连接当前账户。", "Codex is connected to your account.") if self.session_ready else
                            self.tr2("请使用这台电脑上自己的账户。已有登录可直接保存并连接。", "Use your own account. If already signed in, just save and connect."))

    def changed(self):
        self.detail.setText(self.tr2("路径已更改，点击“检测依赖”可复核。", "Paths changed. Click Check installation to verify."))
        if self.values()["codex"] != self.initial["codex"]:
            self.session_ready = False
            self.set_login_state()

    def browse(self, key):
        current = self.fields[key].text()
        if key == "codex":
            path, _ = QFileDialog.getOpenFileName(self, self.tr2("选择 Codex", "Select Codex"),
                                                  str(Path(current).parent), "Codex (codex.exe)")
        else:
            path = QFileDialog.getExistingDirectory(self, self.tr2("选择目录", "Choose folder"), current)
        if path:
            self.fields[key].setText(path)
            self.fields[key].setCursorPosition(0)
            self.check()

    def check(self):
        tr = self.tr2
        try:
            values = self.values()
            asr, tts = (paths.absolute(values[key]) for key in ("asr", "tts"))
            result = deps.inspect(asr, tts)
            extras = components.missing(tts, ("languages",))
            size = round(components.estimate(extras)[0]/1e6)
            self.extras.setText(tr(f"完整语言支持还需下载约 {size} MB。", f"Full language support needs another {size} MB.") if extras else
                                tr("语言组件齐全，可选安装 NVIDIA 加速。", "Language engines ready. NVIDIA acceleration is optional."))
            cli = paths.find_codex(paths.Installation(codex=values["codex"]))
            issues = []
            if not cli:
                issues.append("codex.exe")
            if not values["workspace"] or not paths.absolute(values["workspace"]).is_dir():
                issues.append(tr("新会话目录", "Workspace"))
            for key in ("asr", "tts"):
                issues.extend(result[key])
            n = len(voicepack.scan(tts)[0])
            if issues:
                self.summary.setText(tr("找不到以下组件，请选择正确的路径或重新解压完整发布包。", "Missing items. Select their folders or extract the entire release again."))
                self.detail.setText("  ·  ".join(issues[:3]))
                self.detail.setToolTip("\n".join(issues))
                return False
            self.summary.setText(tr(f"Codex、语音识别和语音合成已就绪。检测到 {n} 个音色插件。", f"Codex and both speech engines found. {n} voice plug-ins detected."))
            extra = result["tools"] + result["plugins"]
            self.detail.setText(tr(f"有 {len(extra)} 个可选组件或音色异常，悬停查看。", f"{len(extra)} optional items need attention. Hover for details.") if extra else
                                tr("可选组件正常。声音插件位于合成目录下的 Voices 文件夹。", "Optional components found. Voice plug-ins go in the Voices subfolder."))
            self.detail.setToolTip("\n".join(extra[:30]) if extra else str(voicepack.folder(tts)))
            return True
        except (OSError, ValueError, RuntimeError) as exc:
            self.detail.setText(str(exc)[:220])
            return False

    def open_components(self):
        tts = paths.absolute(self.values()["tts"])
        if not (tts/"voma-v1.json").is_file() or deps.missing(tts,deps.CORE_TTS):
            QMessageBox.warning(self,paths.APP,self.tr2("请先选择解压后的语音合成目录。", "Choose the extracted speech output folder first."))
            return
        dlg = ComponentDialog(self,tts)
        dlg.exec()
        self.restart_needed |= dlg.installed
        dlg.deleteLater()
        self.check()
        if self.restart_needed:
            self.extras.setText(self.tr2("安装完成。保存并连接后重启。","Installed. Save and connect to restart."))

    def start_login(self):
        if self._worker and self._worker.is_alive():
            self.cancelled.set()
            return
        values = self.values()
        cli = paths.find_codex(paths.Installation(codex=values["codex"]))
        if not cli:
            self.check()
            self.status.setText(self.tr2("请先指定 codex.exe。", "Choose codex.exe first."))
            return
        self.cancelled.clear()
        self.completed.clear()
        self._error, self._outcome = "", False
        self.login.setText(self.tr2(" 取消登录", " Cancel sign-in"))
        self.apply.setEnabled(False)
        self.install.setEnabled(False)
        self.fields["codex"].setEnabled(False)
        self.status.setText(self.tr2("请在系统浏览器中完成登录。完成后此窗口将自动更新。", "Finish signing in with your browser. This window will update automatically."))
        self._worker = threading.Thread(target=self._sign_in, args=(cli,), name="mayonaka-login", daemon=True)
        self._worker.start()
        self._timer.start()

    def _sign_in(self, path):
        client = Codex(paths.ROOT, executable=path)
        try:
            self._outcome = client.signed_in() or client.login(os.startfile, self.cancelled)
        except Exception as exc:
            # Keep potentially sensitive callback URLs and auth errors out of diagnostics.
            self._error = type(exc).__name__
        finally:
            client.close()
            self.completed.set()

    def _check_login(self):
        if not self.completed.is_set():
            return
        self._timer.stop()
        self.apply.setEnabled(True)
        self.install.setEnabled(True)
        self.fields["codex"].setEnabled(True)
        self.login.setText(self.tr2(" 用 ChatGPT 登录", " Sign in with ChatGPT"))
        self.session_ready = bool(self._outcome)
        self.set_login_state()
        if self._outcome:
            self.status.setText(self.tr2("登录成功。点击“保存并连接”加载自己的会话。", "Signed in. Save and connect to load your chats."))
        elif self._error:
            self.status.setText(self.tr2("登录未完成。可重试，或先在 Codex 客户端中登录。", "Sign-in did not finish. Retry or sign in with Codex first.") + "  " + self._error)

    def save(self):
        if not self.check():
            return
        values = self.values()
        changes = {k for k in values if values[k] != self.initial[k]}
        updated = paths.Installation(**{k: (paths.portable_path(v) if v else "") if k in changes else getattr(self.original,k)
                                       for k,v in values.items()})
        self.model_changes = self.restart_needed or bool(changes & {"asr", "tts"})
        self.connection_changes = bool(changes & {"codex", "workspace"})
        try:
            updated.save()
        except OSError as error:
            QMessageBox.warning(self, paths.APP, str(error))
            return
        self.workspace = paths.absolute(updated.workspace) if updated.workspace else paths.ROOT
        self.accept()

    def done(self, result):
        self.cancelled.set()
        self._timer.stop()
        super().done(result)


class ComponentDialog(QDialog):
    """Download only on an explicit click. All file I/O runs off the GUI thread."""
    def __init__(self, parent, home):
        super().__init__(parent)
        tr = self.tr2 = parent.tr2
        self.home = home
        self.packages = []
        self.installed = False
        self.worker = None
        self.cancel_event = threading.Event()
        self.outcome = None
        self.update_info = None
        self.timer = QTimer(self)
        self.timer.setInterval(140)
        self.timer.timeout.connect(self.tick)
        self.setWindowTitle(tr("安装组件", "Install components"))
        self.setMinimumWidth(505)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(25,21,25,20)
        layout.setSpacing(12)
        layout.addWidget(label(tr("完整安装与校验", "Install and verify"),"dialogtitle"))
        self.lang = QCheckBox(tr("多语言朗读和通用音色插件支持", "Multilingual speech and shared voice engines"))
        self.lang.setChecked(True)
        self.gpu = QCheckBox(tr("NVIDIA 加速（需要兼容显卡和驱动）","NVIDIA acceleration (compatible GPU and driver required)"))
        for box in (self.lang,self.gpu):
            layout.addWidget(box)
            box.toggled.connect(self.describe)
        self.summary = explanation("")
        layout.addWidget(self.summary)
        layout.addWidget(explanation(tr(
            "从 GitHub、Hugging Face、PyPI 获取选中组件并核对 SHA-256。只写入合成目录，不添加可选音色或更改系统设置。安装前请阅读各组件许可。",
            "Downloads from GitHub, Hugging Face and PyPI are checked with SHA-256. Files stay in the speech output folder. No selectable voices or system settings are added. Review the licenses before installing.")))
        self.bar = QProgressBar()
        self.bar.setRange(0,1000)
        self.bar.setValue(0)
        layout.addWidget(self.bar)
        self.note = explanation("")
        self.note.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.note)
        row = QHBoxLayout()
        info = button("link",tr(" 组件与许可", " Components and licenses"),size=15)
        info.clicked.connect(self.open_licenses)
        row.addWidget(info)
        row.addStretch()
        self.cancel = button("",tr("关闭","Close"))
        self.cancel.clicked.connect(self.reject)
        row.addWidget(self.cancel)
        self.start = button("",style="primary")
        self.start.clicked.connect(self.begin)
        row.addWidget(self.start)
        layout.addLayout(row)
        self.describe()

    def open_licenses(self):
        for loc in (paths.ROOT/"NOTICE.md",paths.ROOT/"Licenses",paths.ROOT/"README.txt"):
            if loc.exists():
                os.startfile(str(loc))
                return

    def describe(self):
        tr = self.tr2
        self.kinds = [key for key,box in (("languages",self.lang),("gpu",self.gpu)) if box.isChecked()]
        self.packages = components.missing(self.home,self.kinds)
        size,peak = (round(n/1e6) for n in components.estimate(self.packages))
        self.summary.setText(tr(f"预计下载 {size} MB，安装期间最多另需 {peak} MB。",f"Download {size} MB. Allow up to {peak} MB additional disk space."))
        self.start.setText(tr("开始安装","Install") if self.packages else tr("校验文件","Verify files"))
        self.note.setText(str(self.home))

    def begin(self):
        if self.worker and self.worker.is_alive():
            return
        self.cancel_event.clear()
        self.outcome = self.update_info = None
        for obj in (self.lang,self.gpu,self.start):
            obj.setEnabled(False)
        self.bar.setRange(0,0)
        self.note.setText(self.tr2("正在校验文件…","Verifying files…"))
        self.cancel.setText(self.tr2("取消","Cancel"))
        self.worker = threading.Thread(target=self.process, name="mayonaka-components",daemon=True)
        self.worker.start()
        self.timer.start()

    def progress(self, name, done, total, stage):
        self.update_info = (name,done,total,stage)

    def process(self):
        try:
            packages = self.packages
            if packages:
                components.install(self.home,packages,self.cancel_event,self.progress)
                self.installed = True
            else:
                errors = deps.validate_release(hashes=True, cancel=self.cancel_event)
                if self.cancel_event.is_set():
                    raise components.Cancelled()
                if errors:
                    self.outcome = "broken", "\n".join(errors[:4])
                    return
            remaining = components.missing(self.home,self.kinds,hashes=True)
            if self.cancel_event.is_set():
                raise components.Cancelled()
            self.outcome = ("repair",remaining) if remaining else ("ok",None)
        except components.Cancelled:
            self.outcome = "cancel",None
        except Exception as exc:
            self.outcome = "error",str(exc)[:300]

    def tick(self):
        tr = self.tr2
        if self.update_info:
            name,done,total,stage = self.update_info
            self.bar.setRange(0,1000)
            self.bar.setValue(int(1000*done/total))
            step = tr("下载", "Downloading") if stage=="download" else tr("校验", "Verifying")
            self.note.setText(f"{step}  {name}   ·   {done/1e6:.1f} / {total/1e6:.1f} MB")
        if self.outcome is None or self.worker.is_alive():
            return
        self.timer.stop()
        self.cancel.setEnabled(True)
        self.cancel.setText(tr("关闭","Close"))
        self.bar.setRange(0,1000)
        for obj in (self.lang,self.gpu,self.start):
            obj.setEnabled(True)
        self.describe()
        status,details = self.outcome
        if status=="ok":
            self.bar.setValue(1000)
            self.note.setText(tr("安装完成，请保存并连接以重启。","Installed. Save and connect to restart.") if self.installed else
                              tr("校验通过。","Verification passed."))
        elif status=="repair":
            self.packages = details
            mb = components.estimate(details)[0]/1e6
            self.summary.setText(tr(f"需要重新下载 {mb:.1f} MB。", f"Repair requires {mb:.1f} MB."))
            self.note.setText(tr("有文件与原版不符，点击修复以重新安装。","Some files differ from the originals. Repair to reinstall them."))
            self.start.setText(tr("修复","Repair"))
        elif status=="broken":
            self.note.setText(tr("基础包有缺失或损坏，请重新解压。","Re-extract the original archive to fix the following files.")+"\n"+details)
        elif status=="error":
            self.note.setText(tr("未完成，可重试。","Incomplete. You can retry.")+"\n"+details)
        else:
            self.note.setText(tr("已取消。再次安装时会保留已完成的部分。","Cancelled. Completed downloads will be reused."))

    def done(self, code):
        if self.worker and self.worker.is_alive():
            self.cancel_event.set()
            self.cancel.setEnabled(False)
            self.note.setText(self.tr2("正在取消…","Cancelling…"))
            return
        super().done(code)
