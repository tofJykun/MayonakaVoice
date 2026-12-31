"""Deterministic UI inspection fixture. No live chat or audio access."""
from pathlib import Path
import os
import shutil
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")

from main import make_app
from dot.settings import Settings
from dot.window import Window
from dot.dialogs import SettingsDialog, VoicePicker, AppAudioDialog, SessionRulesDialog
from dot.reading_guide import marker
from dot.setup_ui import SetupDialog


def showcase(app):
    """Compose unmodified chat screenshots and their actual RGB values for the guide."""
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen
    from dot import colors
    folder = ROOT / ".work/themes"
    entries = list(colors.PRESETS.items()) + [("custom", colors.custom_scheme("#172C2C", "#B9DED3", "#DBF5EB"))]
    width, height, margin, gap = 782, 532, 46, 32
    row = height + 84
    sheet = QImage(2*width + gap + 2*margin, 3*row + 2*margin + 42, QImage.Format_RGB32)
    sheet.fill(QColor("#F3F5F8"))
    p = QPainter(sheet)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    def font(size, bold=False):
        f = QFont(app.font())
        f.setPixelSize(size)
        f.setWeight(QFont.DemiBold if bold else QFont.Normal)
        p.setFont(f)
    try:
        font(34, True)
        p.setPen(QColor("#193347"))
        p.drawText(margin, 63, "MayonakaVoice")
        font(23)
        p.setPen(QColor("#4C6271"))
        p.drawText(margin + 310, 62, "外观预览   /   Appearance")
        for i, (key, scheme) in enumerate(entries):
            x = margin + (width+gap)*(i % 2)
            y = 136 + row*(i // 2)
            source = QImage(str(folder/(key+"-chat.png")))
            assert not source.isNull()
            rect = QRect(x, y, width, height)
            p.drawImage(rect, source)
            p.setPen(QPen(QColor("#C9D4DE"), 1))
            p.setBrush(Qt.NoBrush)
            p.drawRect(rect)
            font(23, True)
            p.setPen(QColor("#1B3447"))
            p.drawText(x, y-18, scheme.zh+"   "+scheme.en)
            for j, color in enumerate((scheme.canvas, scheme.rail)):
                xx = x+width - (2-j)*158
                p.setPen(QPen(QColor("#B0BDC9"), 1))
                p.setBrush(QColor(color))
                p.drawRoundedRect(xx, y-39, 29, 25, 5, 5)
                font(20)
                p.setPen(QColor("#435D70"))
                p.drawText(xx+39, y-19, color)
    finally:
        p.end()
    assert sheet.save(str(ROOT/"docs/themes.png"))
    for src, dest in (("wine-settings", "appearance"), ("sky-rgb-zh", "rgb"),
                      ("custom-settings-en", "font-en")):
        shutil.copyfile(folder/(src+".png"), ROOT/"docs"/(dest+".png"))


def main():
    from dot import audio, process_audio
    audio.use_virtual_audio()
    app = make_app()
    (ROOT/".work").mkdir(exist_ok=True)
    (ROOT/"docs").mkdir(exist_ok=True)
    if "--themes" in sys.argv:
        from check_themes import check
        check()
        from dot import theme
        theme.apply(app, Settings())
        showcase(app)
    win = Window(Settings(), autostart=False, writable=False)
    win.loaded = win.warm = win.connected = True
    win.resize(1088,768)
    win.show()
    win.populate([{"id":str(i+1),"title":title,"cwd":str(ROOT),"busy":i==1} for i,title in enumerate([
        "整理今天的工作计划","语音助手界面设计","Python 数据处理","准备下周的组会报告","Comparing speech models","给旅行照片分类"])])
    win.update_controls()
    def grab(w, name):
        for _ in range(6):
            app.processEvents()
        assert w.grab().save(str(ROOT/".work"/(name+".png")))
    grab(win,"home")
    win.ctrl.codex.selected = win.ctrl.codex.attached = "3"  # Offline fixture, no server connection.
    win._ready_chat("3","Python 数据处理",[
        ("user","用一句话介绍一下这个程序。"),
        ("agent","你可以直接和 Codex 说话，我会把它的回复读给你听。"),
        ("user","我可以继续之前的对话吗？"),
        ("agent","可以。在左侧选择最近的会话，或者粘贴会话 ID，就能接着聊。")],str(ROOT))
    win.update_controls()
    grab(win,"chat")
    for en in [False, True]:
        win.cfg.language = "en" if en else "zh"
        win.translate()
        if en:
            win.resize(856,654)
            grab(win,"small-en")
        # Local fixture only. Opening and refreshing this panel must never send a turn.
        win.cfg.session_rules = {marker("3"):7}
        panel = SessionRulesDialog(win)
        panel.show()
        assert all(t.isChecked() and t.isEnabled() for t in panel.toggles.values())
        grab(panel,"rules-en" if en else "rules-zh")
        panel.close()
        win.cfg.session_rules = {}
        d=SettingsDialog(win,win.cfg,lambda _:None,lambda _:None,lambda *_:False)
        d.show()
        for i in range(d.tabs.count()):
            d.tabs.setCurrentIndex(i)
            grab(d,("settings-en-" if en else "settings-zh-")+str(i))
        d.tabs.setCurrentIndex(0)
        d.adaptive_memory.setChecked(True)
        grab(d,"memory-en" if en else "memory-zh")
        d.adaptive_memory.setChecked(False)
        # Display illustrative settings without enumerating any real application or device.
        def vb(name):
            name += " (VB-Audio Virtual Cable)"
            return audio.Device("Windows WASAPI|"+name, name, -1, 48000, 2, False)
        from unittest.mock import patch
        with patch.object(process_audio, "applications", return_value=[process_audio.Target(1234,1,"chrome.exe")]):
            d.endpoints = {"input":[vb("CABLE Output")], "output":[vb("CABLE Input")]}
            for flow in ("input","output"):
                route=AppAudioDialog(d,flow)
                if flow=="input":
                    route.apps.setCurrentIndex(1)
                route.show()
                grab(route,("route-en-" if en else "route-zh-")+flow)
                route.close()
        d.close()
        v=VoicePicker(win,win.cfg,lambda *_:None,lambda:None)
        v.show()
        grab(v,"voices-en" if en else "voices-zh")
        v.close()
        setup=SetupDialog(win,en)
        setup.show()
        grab(setup,"setup-en" if en else "setup-zh")
        setup.close()
    win.clear_messages()
    win.title = ""
    win.timing = None
    win.current = ""
    win.update_controls()
    win.resize(825,620)
    grab(win,"home-small")
    win.close()
    for name in ("home","chat","small-en","rules-zh","rules-en","memory-zh","memory-en","settings-zh-0","settings-zh-1","settings-zh-3",
                 "settings-en-3","settings-zh-4","settings-zh-5","settings-zh-6","settings-en-6","voices-zh",
                 "route-zh-input","route-zh-output","route-en-input","route-en-output"):
        shutil.copyfile(ROOT/".work"/(name+".png"), ROOT/"docs"/(name+".png"))


if __name__ == "__main__":
    main()
