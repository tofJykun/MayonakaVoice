import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import shutil
import numpy as np
import pytest
from PySide6.QtWidgets import QDialog

from dot.settings import Settings, TTS_HOME, voices
from dot.dialogs import SettingsDialog, VoicePicker
from dot.window import Window
from dot.delivery import personalize
from dot.paths import Installation, model_home, find_codex, portable_path
from dot import voicepack as vp
from main import make_app


@pytest.fixture
def win():
    app = make_app()
    w = Window(Settings(), autostart=False, writable=False, silent_test=True)
    w.loaded = w.connected = w.warm = True
    w.update_controls()
    w.show()
    app.processEvents()
    yield w
    w.close()
    app.processEvents()


def test_manual_guide_is_a_single_muted_turn_with_no_draft_or_mode_change(win, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QApplication
    from dot.reading_guide import marker
    ctrl = win.ctrl
    assert not win.guide_button.isEnabled()
    sid = "session-test"
    win.current = ctrl.codex.selected = ctrl.codex.attached = sid
    win.cfg.casual = win.cfg.fast_tier = win.cfg.auto_speak = True
    win.entry.setPlainText("尚未提交的研究草稿")
    queued = []
    monkeypatch.setattr(ctrl.network, "post", lambda *task: queued.append(task))
    monkeypatch.setattr(ctrl.audio, "post", lambda *args: pytest.fail("guide must not start any audio"))
    seen = []
    def turn(text, **options):
        seen.append(text)
        assert not options["casual"] and not options["fast_tier"]
        assert options["required_thread"] == sid
        options["ready"](1.)
        options["accepted"]()
        ctrl._codex_event("answer", ("已读取", 2.))
        return "已读取"
    monkeypatch.setattr(ctrl.codex, "turn", turn)
    win.update_controls()
    assert win.guide_button.isEnabled() and queued == []
    win.guide_button.click()
    dlg = win.rules_dialog
    assert dlg.sid == sid and not queued
    assert not any(c.isChecked() for c in dlg.toggles.values())
    dlg.toggles[2].click()
    dlg.toggles[2].click()
    assert len(queued) == 1 and not win.guide_button.isEnabled()
    fn, *args = queued.pop()
    fn(*args)
    QApplication.processEvents()
    assert len(seen) == 1 and seen[0].count("VOICE-GUIDE.md") == 1
    assert "[[" not in seen[0] and not queued
    assert win.entry.toPlainText() == "尚未提交的研究草稿"
    assert win.cfg.casual and win.cfg.auto_speak and win.cfg.fast_tier and not win.cfg.phrase_flow
    assert win.cfg.session_rules == {marker(sid):2}
    path = tmp_path / "cfg.json"
    win.cfg.save(path)
    assert Settings.read(path).session_rules == {marker(sid):2}
    for bit,mask in ((4,6),(1,7),(2,5),(1,4),(4,0),(2,2),(2,0)):
        before = len(seen)
        dlg.toggles[bit].click()
        assert len(queued) == 1
        fn, *args = queued.pop()
        fn(*args)
        QApplication.processEvents()
        assert len(seen) == before + 1
        assert win.cfg.session_rules.get(marker(sid),0) == mask
        assert sum(i for i,w in dlg.toggles.items() if w.isChecked()) == mask
        assert (".md" in seen[-1]) == bool(mask & bit)
    assert not win.cfg.session_rules
    dlg.accept()
    assert not queued
    ctrl.codex.selected = "elsewhere"
    win.update_controls()
    win.guide_button.click()
    assert not win.guide_button.isEnabled() and not queued


def test_guide_not_sent_on_failed_selection_or_missing_file(win, monkeypatch, tmp_path):
    from dot import reading_guide
    win.current = win.ctrl.codex.selected = win.ctrl.codex.attached = "demo"
    win.entry.setPlainText("草稿")
    win.last_text = "上次的内容"
    win.update_controls()
    assert win.guide_button.isEnabled()
    monkeypatch.setattr(reading_guide, "ROOT", tmp_path)
    monkeypatch.setattr(win.ctrl.network, "post", lambda *a: pytest.fail("file missing"))
    win.guide_button.click()
    win.rules_dialog.toggles[1].click()
    assert not win.ctrl.job
    win._done("unsent", "guide", "switched")
    assert win.entry.toPlainText() == "草稿" and not win.cfg.session_rules
    win.rules_dialog.reject()


def test_replay_keeps_cues_private_from_display_and_copy_including_history(win,monkeypatch):
    cue = "[[tone=warm]][[read=这句话|*值得*|想一想]]"
    body = "这句话值得想一想。"
    spoken = []
    monkeypatch.setattr(win, "replay", spoken.append)
    win._ready_chat("sample","sample",[("agent",cue+body)],"")
    bubble = win.messages[-1]
    assert bubble.body.text() == bubble.text == body
    bubble.play.click()
    assert spoken == [cue+body]
    win._agent_text(body[:3])
    win.on_event("answer", cue+body)
    assert win.messages[-1].body.text() == body
    win.messages[-1].play.click()
    assert spoken == [cue+body, cue+body]
    win.add_message("user", cue+body)
    assert win.messages[-1].text == cue+body


def test_model_list_follows_the_connected_account_and_keeps_current_selection(win):
    win.on_event("models", ["first", "voice"])
    dialog = SettingsDialog(win, win.cfg, lambda cfg: None)
    win.settings_dialog = dialog
    assert dialog.chat_model.currentData() == ""
    assert dialog.chat_model.count() == 3
    dialog.chat_model.choose("voice")
    win.on_event("models", ["other", "voice"])
    assert dialog.chat_model.currentData() == "voice" and dialog.chat_model.findData("first") < 0
    dialog.save_settings()
    assert dialog.cfg.casual_model == "voice" and win.cfg.casual_model == ""
    win.settings_dialog = None
    dialog.deleteLater()


def test_select_modes_and_preview_unsaved_settings(win):
    assert "MayonakaVoice" in win.windowTitle()
    assert not win.cfg.fast_tier and not win.cfg.casual and win.cfg.proactive
    for w in (win.mode, win.fast, win.respond):
        w.click()
    assert win.ctrl.settings.casual and win.ctrl.settings.fast_tier and not win.ctrl.settings.proactive
    pending = []
    d = SettingsDialog(win, win.cfg, lambda cfg: None, None, lambda key, cfg: pending.append((key, cfg)) or True)
    assert not d.reserve_gpu.isChecked()
    d.reserve_gpu.click()
    d.reading.choose("ko")
    d.wake_name.setText("牢大")
    d.wake_aliases.setText("老大,劳大")
    d.wake_seconds.setValue(7)
    d.habits.click()
    d.habit_fields["prefix"].setText("嘿，")
    d.habit_fields["sentence_suffix"].setText("呀")
    d.replacements.setPlainText("你好 = 早上好\n冗词 =")
    d.changer.click()
    assert not d.phrase_flow.isChecked()
    d.phrase_flow.click()
    d.tone.choose("bright")
    d.effect.choose("robot")
    d.pitch.setValue(4)
    d.formant.setValue(111)
    d.test.click()
    assert pending[0][1].phrase_flow and not win.cfg.phrase_flow
    assert pending[0][1].effect == "robot" and pending[0][1].reading_language == "ko"
    assert personalize("冗词你好。", pending[0][1]) == "嘿，早上好呀。"
    assert win.cfg.effect == "custom" and win.cfg.reading_language == "auto"
    d.finished_playing()
    d.save_settings()
    assert d.result() == QDialog.Accepted and d.cfg.tone == "bright"
    assert d.cfg.phrase_flow
    assert d.cfg.reserve_gpu and not win.cfg.reserve_gpu
    assert d.cfg.wake_aliases == "老大,劳大" and d.cfg.wake_seconds == 7
    assert d.cfg.pitch == 4 and d.cfg.formant == 111 and d.cfg.changer


def test_files_are_selectable_text_only(win):
    b = win.add_message("agent", "报告已保存。")
    assert b.files.isHidden()
    b.update_text("报告已保存。[报告](F:/dev/my%20file.md)")
    assert not b.files.isHidden() and b.references == [r"F:\dev\my file.md"]
    b.update_text("结束")
    assert b.files.isHidden()


def test_picker_bilingual_search_filter_and_preview(win):
    if "rvc:luka" not in voices():
        pytest.skip("Optional voice pack")
    previews = []
    d = VoicePicker(win, win.cfg, lambda k, cfg: previews.append((k, cfg)) or False, lambda: None)
    d.category.choose("vocaloid")
    for query in ("Megurine", "巡音", "巡音ルカ"):
        d.filter.setText(query)
        assert d.value == "rvc:luka" and d.list.count() == 1
    d.preview_language.choose("ja")
    d.play.click()
    assert previews[0][1].reading_language == "ja" and win.cfg.reading_language == "auto"
    d.category.choose("kamitsubaki")
    d.filter.clear()
    assert d.list.count() >= 5
    d.close()


def test_relative_dependency_paths_survive_copy(tmp_path):
    a, b = tmp_path/"first", tmp_path/"复 制"
    (a/"Runtime/Codex/bin").mkdir(parents=True)
    (a/"Runtime/Codex/bin/codex.exe").touch()
    (a/"portable.json").write_text("{}")
    cfg = Installation(codex=portable_path(a/"Runtime/Codex/bin/codex.exe", a), asr="models/input")
    cfg.save(a/"data/installation.json")
    shutil.copytree(a, b)
    c = Installation.read(b/"data/installation.json")
    assert find_codex(c,b,{}) == b/"Runtime/Codex/bin/codex.exe"
    assert model_home("asr",c,b,{}) == b/"models/input"
    assert model_home("tts",c,b,{}) == b/"Runtime/SherpaONNX-TTS"
    assert find_codex(Installation(codex="bad.cmd"),b,{}) is None
    assert model_home("asr",c,b,{"MAYONAKA_ASR_HOME":str(a)}) == a


def test_cloud_controls_cancel_clear_disable_and_labels(win):
    from dot.services import unseal
    settings=SettingsDialog(win,win.cfg,lambda _:None)
    assert not settings.cloud_switch.isChecked()
    assert not any(w.isEnabled() for w in settings.cloud_fields.values())
    settings.cloud_switch.click()
    settings.cloud_fields["volc_key"].setText("example-only")
    assert settings.read_cloud()
    assert unseal(settings.cfg.cloud_keys)=={"volc_key":"example-only"}
    assert not win.cfg.cloud_voices and not win.cfg.cloud_keys
    settings.cfg.voice="volc:bv012"
    settings.clear_cloud.click()
    assert settings.read_cloud() and not settings.cfg.cloud_keys
    settings.cloud_switch.click()
    settings.save_settings()
    assert settings.cfg.voice=="kokoro:3" and not settings.cfg.cloud_voices


def test_online_picker_marks_cost_and_uses_selected_config(win):
    if "volc:bv012" not in voices(services=True):
        pytest.skip("Optional cloud voice descriptors")
    previews=[]
    win.cfg.cloud_voices=True
    d=VoicePicker(win,win.cfg,lambda k,cfg:previews.append((k,cfg)) or False,lambda:None)
    d.filter.setText("新闻男声")
    assert d.value=="volc:bv012" and "计费" in d.tip.text()
    d.play.click()
    assert previews[0][0]=="volc:bv012" and previews[0][1].cloud_voices
    assert win.cfg.voice=="kokoro:3"
    d.close()
