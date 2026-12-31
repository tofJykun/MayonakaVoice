import json
import re
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from dot.controller import Controller
from dot.delivery import (delivery_for, early_phrase, phrases, personalize, style_tag, spoken_reply, files_in,
                          PROSODY, EFFECTS)
from dot.effects import apply
from dot.settings import Settings


def test_habits_only_affect_spoken_reply():
    text = "做好了。现在检查报告！"
    cfg = Settings(prefix="主人，", suffix="就这样。", sentence_suffix="喵", replacements={"报告":"简报"})
    assert "主人" not in spoken_reply(text, cfg)[0]
    cfg.habits = True
    spoken, _ = spoken_reply(text, cfg)
    assert spoken == "主人，做好了喵。 现在检查简报喵!就这样。"
    assert text == "做好了。现在检查报告！"


def test_structured_results_are_never_read_as_actions_or_raw_fields():
    from dot.delivery import structured_reply
    for raw in ('{"outcome":"allow"}', ' [1,2,3] ', '~~~json\n{"path":"C:/work.txt"}\n~~~',
                chr(96)*3+'json\n[{"code":0}]\n'+chr(96)*3):
        assert structured_reply(raw)
        assert early_phrase(raw) == ""
        assert spoken_reply(raw,Settings())[0] == "这次回复是结构化数据，原文在屏幕上。"
        assert spoken_reply(raw,Settings(language="en",full=True))[0] == "The structured reply is on screen."
        assert "allow" not in spoken_reply("[[tone=bright]] "+raw, Settings(casual=True))[0]
    assert not structured_reply("请看下面的表格。")
    assert not structured_reply('[link](https://example.org)')
    assert not structured_reply('{"x":2} 后面有解释。')
    assert not structured_reply("[未完成]")
    assert spoken_reply('任务完成。', Settings())[0] == "任务完成。"


def test_substitution_is_literal_non_recursive_and_bounded():
    cfg = Settings(habits=True, replacements={"C++":"西加加", "西加加":"错误", "C":"bad", ".+":"OK"})
    assert personalize("C++ .+", cfg) == "西加加 OK"
    cfg.replacements = {"a":"aaaa"}
    assert personalize("a", cfg) == "aaaa"
    cfg.replacements = {"test":""}
    assert personalize("a test", cfg) == "a"
    cfg.replacements = {}
    cfg.sentence_suffix = "right"
    assert personalize("Pi is 3.14. Yes?", cfg) == "Pi is 3.14 right. Yes right?"


def test_optional_style_tags_and_local_intent():
    cfg = Settings()
    assert style_tag("[[tone=warm]] That's all.") == ("warm", "That's all.")
    assert style_tag("〔语气：轻快〕今天出发。") == ("bright", "今天出发。")
    assert style_tag("[[tone=unknown]] Stay.")[0] == ""
    assert delivery_for("你想聊点什么？", cfg).name == "question"
    assert delivery_for("这次失败了！", cfg).name == "serious"
    assert delivery_for("没关系，慢慢来。", cfg).name == "warm"
    assert delivery_for("恭喜你！", cfg).name == "bright"
    assert delivery_for("开始。",cfg,"bright").name == "bright"
    cfg.prosody = False
    assert delivery_for("恭喜你！",cfg,"serious").name == "neutral"
    cfg.prosody = True
    firsts = list(phrases("做好了。今天想试试什么呢？", cfg))
    assert firsts[0][3].name == "neutral" and firsts[-1][3].name == "question"


def test_streaming_never_repeats_the_lead_and_never_voices_code():
    from dot.delivery import complete_opening
    assert early_phrase("北京。") == "北京。"
    assert early_phrase("[[tone=warm]] 好！") == "好！"
    assert early_phrase("Yes!") == "Yes!"
    assert not early_phrase("3.")
    assert not complete_opening("我在检查")
    assert not complete_opening("# Report\nTry this.")
    assert not complete_opening("[report](C:/result.csv) is ready.")
    assert not complete_opening("这次的代码是 " + chr(96) + "return False" + chr(96) + "。")
    assert complete_opening("[[tone=serious]] 检查完成。下一步") == "检查完成。"
    assert complete_opening("I checked 3.14 files. Here") == "I checked 3.14 files."
    assert not early_phrase("尝试生成")
    assert not early_phrase("[[tone=war")
    assert not early_phrase("请运行 " + chr(96) + "hello" + chr(96) + "。")
    assert not early_phrase("公式 x=3.14。")
    assert early_phrase("[[tone=warm]] 没关系，慢慢") == "没关系，"
    ctl = Controller(Settings(casual=True), lambda *a: None)
    try:
        job = ctl._new_job("typed")
        job.lead = "没关系，"
        job.final_text = "[[tone=warm]] 没关系，慢慢来。请休息一下。"
        job.final_ready.set()
        pieces = list(ctl._playback_parts(job, "[[tone=warm]] 没关系，慢慢"))
        assert "".join(p[0] for p in pieces).replace(" ","") == "没关系,慢慢来。请休息一下。"
        assert pieces[0][3].name == "warm"
    finally:
        ctl.close()


def test_voice_mode_streaming_is_disabled_when_whole_message_rules_are_active():
    ctl = Controller(Settings(casual=True, habits=True), lambda *a: None)
    try:
        seen = []
        ctl._play = lambda *a: seen.append(a)
        job = ctl._new_job("typed")
        ctl._codex_event("delta", ("这就开始。", 1.23))
        assert not job.reply_started
        job.settings.habits = False
        ctl._codex_event("delta", ("这就开始。下一句", 1.4))
        ctl._codex_event("answer", ("这就开始。下一句。", 1.8))
        assert job.received == 1.4 and job.final_ready.is_set()
    finally:
        ctl.close()


def test_display_paths_are_local_data_only():
    path = r"F:\Work\My Report.pdf"
    result = "[报告](F:/Work/My%20Report.pdf) 已写入。" + path + "。"
    assert files_in(result) == [path]
    assert files_in("https://example.com/abc.pdf") == []
    assert "文件位置" in spoken_reply(result, Settings())[0]
    assert "Work" not in spoken_reply(result, Settings())[0]


def test_all_effects_are_finite_unchanged_bypass_and_independent_pitch():
    import parselmouth as pm
    rate = 24000
    t = np.arange(rate, dtype=np.float32)/rate
    x = (.30*np.sin(2*np.pi*220*t)+.15*np.sin(2*np.pi*440*t)).astype(np.float32)
    cfg = Settings()
    assert apply(x, rate, cfg, PROSODY["neutral"], True) is x
    cfg.changer = True
    for effect in EFFECTS:
        cfg.effect = effect
        v = apply(x, rate, cfg, PROSODY["neutral"], True)
        assert np.isfinite(v).all() and np.max(np.abs(v)) <= .961
        assert len(x)*.96 < len(v) < len(x)*1.25
    cfg.effect, cfg.pitch, cfg.formant = "custom", 4, 110
    y = apply(x, rate, cfg, PROSODY["neutral"], True)
    hz = pm.Sound(y, sampling_frequency=rate).to_pitch().selected_array["frequency"]
    assert abs(220*2**(4/12)-np.median(hz[hz>0])) < 5
    assert abs(len(y)-len(x)) < 128


def test_invalid_effect_preferences_are_bounded(tmp_path):
    path = tmp_path/"dot.json"
    path.write_text(json.dumps(dict(changer=True, pitch=22, formant=222, tone="n/a",
                                    effect="../foo", replacements={"ok":3, "a":"b"})), encoding="utf-8")
    cfg = Settings.read(path)
    assert (cfg.effect,cfg.pitch,cfg.formant,cfg.tone)==("custom",8,125,"auto")
    assert cfg.replacements=={"a":"b"}


def test_pitch_matching_preserves_headroom(monkeypatch):
    import numpy as np
    from dot import effects
    sound=np.asarray([.3,-.6,.15],np.float32)
    monkeypatch.setattr(effects,"_tune",lambda *a,**kw:sound*2)
    output=effects.match_pitch(sound,24000,127)
    assert .93 < float(np.abs(output).max()) <= .941
    assert np.allclose(output/sound,output[0]/sound[0])
