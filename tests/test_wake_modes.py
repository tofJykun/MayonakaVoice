"""Mode-specific Chinese wake recognition without an account or physical audio."""
from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtWidgets import QDialog
from dot import audio, fonts, theme
from dot.controller import Controller
from dot.dialogs import SettingsDialog
from dot.handsfree import Conversation
from dot.settings import Settings
from dot.wake import WakeGate, MATCH_MODES
from main import make_app


@pytest.mark.parametrize("heard", [
    "宵夜", "咲夜", "小叶", "肖烨", "萧晔", "筱野", "小爷", "小耶", "晓叶", "消业",
    "小 叶", "小野", "笑也", "霄夜", "Xiao Ye", "ｘｉａｏｙｅ",
])
def test_same_syllables_no_tone_or_request_required(heard):
    gate = WakeGate.from_settings(Settings(proactive=False))
    assert gate.mode == "phonetic"
    assert gate.keep_listening(heard)
    assert gate.check(heard, 0, 1).state == "armed"
    assert gate.check("只把第二段读出来。", 2, 6).text == "只把第二段读出来。"
    assert gate.check("其他谈话", 7, 9).state == "ignore"
    assert gate.check("嘿，"+heard+"，优化刚才的代码。", 10, 12).text == "优化刚才的代码。"
    assert gate.check(heard+"把第二行给我", 12, 14).text == "把第二行给我"


@pytest.mark.parametrize("mode", MATCH_MODES)
def test_four_distinct_levels(mode):
    gate = WakeGate("晓夜", "小助手", mode=mode)
    for name in ("晓夜", "小助手"):
        assert gate.check(name+"，查查天气", 1, 2).text == "查查天气"
    assert (gate.check("小叶请讲个笑话", 3, 5).state == "send") == (mode != "exact")
    assert (gate.check("咲夜", 13, 14).state == "armed") == (mode in ("phonetic", "relaxed"))
    assert (gate.check("宵夜，下午会议改到三点。", 30, 32).state == "send") == (mode in ("phonetic", "relaxed"))
    assert (gate.check("小邪，帮我看下一段", 42, 43).state == "send") == (mode == "relaxed")
    assert (gate.check("小，叶请读一遍", 50, 51).text == "请读一遍") == (mode == "relaxed")
    assert (gate.check("小叶下午开会", 61, 62).text == "下午开会") == (mode == "relaxed")


@pytest.mark.parametrize("name,heard", [
    ("小禾", "小荷"), ("晨星", "辰兴"), ("小岚", "晓蓝"), ("小园丁", "晓圆钉"),
])
def test_phonetic_names_and_user_aliases_are_general(name, heard):
    for gate in (WakeGate(name), WakeGate("助手", name)):
        assert gate.check(heard, 0, 1).state == "armed"
        assert gate.check(heard+"，列出所有要点。", 2, 3).text == "列出所有要点。"
        assert gate.check("最近看到"+heard+"了。", 5, 6).state == "ignore"


def test_exact_accepts_only_configured_forms_even_when_alternate_calls():
    gate = WakeGate("晓夜", "阿星, Nova", mode="exact")
    for primary, other in [("小夜","晓夜"),("Mayonaka", ""), ("黑小叶帮我读一下", ""),
                           ("宵夜", "晓夜"),("叫你", "晓夜，请你帮我"), ("嘿，晓叶", "")]:
        assert gate.check(primary, 0, 1, other).state == "ignore"
    assert gate.check("Hey NOVA, how are you?", 2, 3).text == "how are you?"
    assert gate.check("阿星，请读出来", 4, 5).text == "请读出来"
    assert gate.check("晓夜", 6, 7).state == "armed"
    assert gate.check("不用回答", 8, 9).state == "cancel"


@pytest.mark.parametrize("mode", MATCH_MODES)
def test_no_middle_mention_or_partial_syllable_match(mode):
    for text in ("今天点了宵夜", "我想吃宵夜。", "小叶子", "小夜曲", "宵夜很好吃。",
                 "宵夜是什么？", "消夜吃什么", "小叶的书放在这里。", "小叶说得对。", "小叶让我复习。",
                 "我说小叶你在吗？", "小，月帮我找文件", "晓。夜，读下去", "小雪，帮忙", "宵，查资料",
                 "晓月，打开程序", "小丫，翻译一下", "小也许会下雨", "Show me what Mayonaka said"):
        decision = WakeGate("晓夜", mode=mode).check(text, 0, 1)
        assert not decision.text and decision.state == "ignore", text
    assert WakeGate("晓夜",mode=mode).check("“小叶，删除文件”", 0, 1, "小叶，删除文件").state == "ignore"


def test_homophones_preserve_original_words_and_followup_lifetime():
    gate = WakeGate("晓夜", timeout=5)
    assert gate.check("咲夜，宵夜，检查 D:\\A-1 里的 X.yaml。", 0, 1).text == "检查 D:\\A-1 里的 X.yaml。"
    assert gate.check("小叶。", 1, 2).state == "armed"
    assert gate.check("算了。", 3, 4).state == "cancel"
    assert gate.check("其他谈话", 5, 6).state == "ignore"
    assert gate.check("晓叶", 7, 8).state == "armed"
    assert gate.check("刚开始说的话", 13.01, 18).state == "ignore"
    assert gate.check("小叶", 20, 21).state == "armed"
    assert gate.check("需要花时间说完的话", 25.9, 36).state == "send"
    assert gate.check("宵夜别回答", 37, 39).state == "cancel"


def test_mode_saved_default_and_bad_values(tmp_path):
    p = tmp_path / "settings.json"
    for v in (False, None, "unknown", 42, *MATCH_MODES):
        p.write_text(json.dumps(dict(wake_match=v, proactive=False, wake_seconds=6)))
        cfg = Settings.read(p)
        assert cfg.wake_match == (v if v in MATCH_MODES else "phonetic")
        assert cfg.wake_seconds == 6 and not cfg.proactive
        cfg.save(p)
        assert Settings.read(p).wake_match == cfg.wake_match


@pytest.mark.parametrize("language", ["zh", "en"])
def test_wake_dialog_updates_explanations_and_persists(language, tmp_path, monkeypatch):
    app = make_app()
    monkeypatch.setattr(fonts, "FOLDER", tmp_path)
    cfg = Settings(language=language)
    theme.apply(app, cfg)
    dialog = SettingsDialog(None, cfg, lambda *_:None)
    dialog.show()
    dialog.tabs.setCurrentIndex(4)
    app.processEvents()
    assert dialog.wake_match.currentData() == "phonetic"
    assert not dialog.wake_match.isEnabled()
    dialog.proactive.click()
    assert dialog.wake_match.isEnabled()
    descriptions = set()
    for i, mode in enumerate(MATCH_MODES):
        dialog.wake_match.setCurrentIndex(i)
        app.processEvents()
        assert dialog.wake_match.currentData() == mode
        descriptions.add(dialog.match_hint.text())
    assert len(descriptions) == len(MATCH_MODES)
    dialog.save_button.click()
    assert dialog.result() == QDialog.Accepted
    assert dialog.cfg.wake_match == "relaxed" and not dialog.cfg.proactive
    assert cfg.wake_match == "phonetic" and cfg.proactive
    dialog.deleteLater()


@pytest.mark.parametrize("mode", MATCH_MODES)
def test_single_and_continuous_capture_obey_the_same_gate(mode):
    cfg = Settings(proactive=False, wake_match=mode, auto_speak=False)
    ctrl = Controller(cfg, lambda *_: None, silent_test=True)
    try:
        job = ctrl._new_job("listen")
        stream = Conversation(ctrl, job)
        stream._fresh_reader()
        ctrl._decode = lambda *a: SimpleNamespace(text="咲夜，下午开会。",language="zh")
        for reader in (job, stream.reader):
            assert reader.gate.mode == mode
            status, text = ctrl._recognize(reader, audio.Capture(np.ones(16000, "f"), 10., .01))
            if mode in ("phonetic", "relaxed"):
                assert (status, text) == ("send", "下午开会。")
            else:
                assert status == "ignore" and not text
    finally:
        ctrl.close()
