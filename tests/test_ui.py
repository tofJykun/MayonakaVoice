import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog
from PySide6.QtTest import QTest
import pytest
from main import make_app
from dot.window import Window
from dot.dialogs import SettingsDialog, VoicePicker
from dot.settings import Settings


@pytest.fixture(scope="module")
def app():
    return make_app()


@pytest.fixture
def ui(app):
    win=Window(Settings(),autostart=False,writable=False,silent_test=True)
    win.ctrl._languages_primed=True
    win.loaded=win.connected=win.warm=True
    win.resize(900,660)
    win.show()
    win.update_controls()
    app.processEvents()
    yield win
    win.close()
    app.processEvents()


def test_busy_chats_disabled_and_stale_restore_never_redirects_to_new(ui,app):
    ui.populate([{"id":"a","title":"Occupied","busy":True},{"id":"b","title":"Open"}])
    assert not ui.sessions.item(0).flags() & Qt.ItemIsEnabled
    assert "占用中" in ui.sessions.item(0).text()
    assert ui.sessions.item(1).flags() & Qt.ItemIsEnabled
    ui.language()
    assert "In use" in ui.sessions.item(0).text()
    ui.entry.setPlainText("pending task")
    ui.on_event("session_busy", ("a",""))
    assert not ui.talk.isEnabled() and not ui.submit.isEnabled() and ui.new.isEnabled()
    assert ui.entry.toPlainText() == "pending task"
    ui._ready_chat("b","Open",[], "D:/")
    ui.entry.setPlainText("keep me")
    ui.on_event("session_busy", ("a","b"))
    assert ui.current=="b" and ui.submit.isEnabled() and ui.entry.toPlainText()=="keep me"


def test_language_sidebar_and_send(ui,app):
    assert "对话" in ui.talk.text()
    QTest.mouseClick(ui.lang,Qt.LeftButton)
    assert "talking" in ui.talk.text()
    ui.fold.click()
    assert not ui.rail.isVisible()
    ui.fold.click()
    assert ui.rail.isVisible()
    sent=[]
    ui.ctrl.send_text=sent.append
    ui.entry.setPlainText("hello")
    assert ui.submit.isEnabled()
    QTest.keyClick(ui.entry,Qt.Key_Return)
    assert sent==["hello"] and not ui.entry.toPlainText()


def test_handsfree_tray_can_stop_and_clear_without_focusing_window(ui,app,monkeypatch):
    from PySide6.QtWidgets import QSystemTrayIcon
    monkeypatch.setattr(QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: True))
    monkeypatch.setattr(ui,"writable",True)
    monkeypatch.setattr(ui,"_autostart",True)
    stopped=[]
    monkeypatch.setattr(ui.ctrl,"stop",lambda:stopped.append(True))
    ui.continue_listening=True
    ui.listen_queue=2
    ui.phase="speaking"
    ui._sync_tray()
    assert ui.tray.isVisible()
    assert "暂停收音" in ui.tray.toolTip() and "2" in ui.tray.toolTip()
    ui.tray_stop.trigger()
    app.processEvents()
    assert stopped==[True] and not ui.continue_listening and ui.listen_queue==0
    assert not ui.tray.isVisible()


def test_keyboard_push_and_release(ui,app):
    ui.activateWindow()
    app.processEvents()
    calls=[]
    ui.ctrl.listen=lambda manual=False:calls.append(("listen",manual))
    ui.ctrl.release=lambda:calls.append(("release",True))
    QTest.keyPress(ui, Qt.Key_F8)
    QTest.keyRelease(ui,Qt.Key_F8)
    assert calls==[("listen",True),("release",True)]


def test_click_once_stays_active_in_background_and_stop_is_explicit(ui,app):
    calls=[]
    ui.ctrl.converse=lambda: calls.append("handsfree")
    ui.ctrl.listen=lambda: calls.append("once")
    ui.talk.click()
    ui.showMinimized()
    app.processEvents()
    assert ui.continue_listening and calls==["handsfree"]
    ui.on_event("phase","thinking")
    ui.on_event("queued",2)
    assert "2" in ui.tip.text()
    ui.showNormal()
    ui.talk.click()
    assert not ui.continue_listening and not ui.listen_queue
    ui.cfg.review=True
    ui.talk.click()
    assert not ui.continue_listening and calls==["handsfree","once"]


def test_background_setting_and_transcript_review_are_exclusive(ui):
    d=SettingsDialog(ui,ui.cfg,lambda _:None)
    assert d.switches["listen_ahead"].isEnabled()
    d.switches["continuous"].click()
    assert not d.switches["listen_ahead"].isEnabled()
    d.switches["review"].click()
    assert not d.switches["continuous"].isEnabled()
    d.save_settings()
    assert not d.cfg.continuous and d.cfg.review


def test_dynamic_history_and_bubbles(ui,app):
    ui.populate([{"id":"abcd","title":"会话一","cwd":"D:/"},{"id":"1234","title":"test","cwd":"F:/"}])
    ui._ready_chat("abcd","会话一",[("user","A"),("agent","B")],"D:/")
    assert ui.stack.currentIndex()==1 and ui.current=="abcd"
    assert len(ui.messages)==2 and ui.messages[-1].body.text()=="B"
    ui.on_event("delta","starting")
    ui.on_event("answer","done")
    assert len(ui.messages)==3 and ui.messages[-1].text=="done"
    ui.on_event("review",("请核对","zh"))
    assert ui.entry.toPlainText()=="请核对"
    ui._ready_chat("","",[],"")
    app.processEvents()
    assert ui.stack.currentIndex()==0 and not ui.messages
    assert not ui.entry.toPlainText()


def test_review_keeps_typed_draft_and_switches_only_unsent_losslessly(ui,app):
    sent=[]
    ui.ctrl.send_text=sent.append
    ui.entry.setPlainText("已有草稿")
    ui.on_event("review",("请检查这里","zh","请检查这例"))
    app.processEvents()
    assert ui.alternative.isVisible() and ui.alternative.isEnabled()
    assert ui.entry.toPlainText()=="已有草稿\n请检查这里"
    ui.alternative.click()
    assert not sent and ui.entry.toPlainText()=="已有草稿\n请检查这例"
    ui.language()
    assert ui.alternative.text()=="Alternate"
    ui.alternative.click()
    assert ui.entry.toPlainText()=="已有草稿\n请检查这里"
    ui.entry.insertPlainText("。")
    assert ui.alternative.isHidden() and not ui.readings
    ui.alternative.click()
    assert ui.entry.toPlainText()=="已有草稿\n请检查这里。"
    ui.submit.click()
    assert sent==["已有草稿\n请检查这里。"]
    assert not ui.readings and not ui.entry.toPlainText()


def test_review_never_carries_over_across_sessions(ui,app):
    ui.on_event("review",("Try again.","en","Try a game."))
    assert ui.readings
    ui._ready_chat("fresh","fresh",[],"")
    app.processEvents()
    assert ui.alternative.isHidden() and not ui.readings
    ui.entry.setPlainText("partial")
    ui.on_event("review",("Next.","en"))
    assert ui.entry.toPlainText()=="partial\nNext."
    assert ui.alternative.isHidden()


def test_settings_and_picker(ui,app):
    dlg=SettingsDialog(ui,ui.cfg,lambda _:None)
    dlg.show()
    dlg.speed.setValue(115)
    dlg.terms.setPlainText("派森 = Python")
    dlg.switches["review"].click()
    dlg.save_settings()
    assert dlg.cfg.speed==1.15 and dlg.cfg.glossary=={"派森":"Python"} and dlg.cfg.review
    assert ui.cfg.speed!=dlg.cfg.speed
    v=VoicePicker(ui,ui.cfg,lambda *_:False,lambda:None)
    v.show()
    v.filter.setText("Kokoro")
    assert v.list.count()>=100
    v.filter.setText("kokoro:58")
    assert v.list.count()==1 and v.value=="kokoro:58"
    if "rvc:teto" in v.catalog:
        for alias in ("重音teto","重音テト","Kasane Teto"):
            v.filter.setText(alias)
            assert v.list.count()==1 and v.value=="rvc:teto"
    v.filter.setText("zf_001")
    assert v.list.count()==1 and v.value=="kokoro:3"
    v.play.click()
    assert not v.playing
    v.filter.setText("nothing-123")
    assert not v.apply.isEnabled() and v.list.count()==0
    v.close()


def test_empty_and_busy(ui,app):
    job=ui.ctrl._new_job("listen")
    ui.update_controls()
    assert ui.talk.isEnabled() and not ui.voice.isEnabled() and not ui.submit.isEnabled()
    ui.stop()
    assert job.stop.is_set()
    ui.ctrl._complete(job,"cancel")
    app.processEvents()
    assert ui.voice.isEnabled() and not ui.continue_listening


def test_stale_completion_does_not_cancel_next_listen(ui,app):
    first=ui.ctrl._new_job("hold")
    ui.ctrl._complete(first,"review")
    second=ui.ctrl._new_job("listen")
    ui.continue_listening=True
    ui.phase="listening"
    app.processEvents()
    assert ui.continue_listening and ui.phase=="listening" and ui.ctrl.job is second
    ui.stop()
    ui.ctrl._complete(second,"cancel")


def test_busy_session_keeps_unsent_input_and_preserves_next_draft(ui,app):
    ui.on_event("user",("请检查报告","zh"))
    ui.entry.setPlainText("记得看附件")
    ui.on_event("done",("unsent","listen","This Codex session is busy.",ui.ctrl.serial))
    assert ui.entry.toPlainText()=="请检查报告\n记得看附件"
    assert not ui.messages and "未发送" in ui.last_notice
    assert "其他任务" in ui.last_notice and not ui.continue_listening


def test_mute_switch_is_applied_to_controller(ui,app):
    assert ui.ctrl.settings.auto_speak
    ui.sound.click()
    assert not ui.cfg.auto_speak and not ui.ctrl.settings.auto_speak
    ui.sound.click()
    assert ui.cfg.auto_speak and ui.ctrl.settings.auto_speak


def test_opt_in_enrollment_remove_and_cancel(ui,app):
    pending=[]
    dlg=SettingsDialog(ui,ui.cfg,lambda _:None,pending.append)
    dlg.show()
    dlg.tabs.setCurrentIndex(3)
    assert not dlg.filter_voice.isEnabled() and dlg.record.isEnabled()
    dlg.record.click()
    task=dlg.enrollment
    assert len(pending)==1 and not dlg.save_button.isEnabled()
    task.profile="protected"
    task.done.set()
    dlg.enroll_tick()
    assert dlg.cfg.speaker_profile=="protected" and dlg.filter_voice.isChecked()
    assert not ui.cfg.speaker_profile and not ui.cfg.speaker_filter
    dlg.remove_voice.click()
    assert not dlg.cfg.speaker_profile and not dlg.filter_voice.isChecked()
    dlg.record.click()
    task=dlg.enrollment
    dlg.reject()
    assert task.cancel.is_set() and not ui.cfg.speaker_filter
