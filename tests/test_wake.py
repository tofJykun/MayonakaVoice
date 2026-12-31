from types import SimpleNamespace

import numpy as np
import pytest

from dot.audio import Capture
from dot.controller import Controller
from dot.settings import Settings
from dot.wake import address, name_choices, WakeGate


@pytest.mark.parametrize("spoken,expected", [
    ("牢大，我要查天气。", "我要查天气。"),
    ("嗯，那个，劳大帮我查一下进度。", "帮我查一下进度。"),
    ("嘿，老大！老大，请你讲个笑话。", "请你讲个笑话。"),
    ("牢 大  把第 3 个文件发给我。", "把第 3 个文件发给我。"),
    ("嗨老大你在吗？", "你在吗？"),
    ("喂，牢大，给我解释一下 Python。", "给我解释一下 Python。"),
    ("呼叫老大，What do you think?", "What do you think?"),
])
def test_name_is_an_address(spoken, expected):
    decision = address(spoken, name_choices("牢大"))
    assert decision.state == "send" and decision.text == expected


@pytest.mark.parametrize("spoken", [
    "你说牢大是谁呀？", "牢大爷晚上好。", "我跟老大说了。", "让老大说。", "老大是我的老板。",
    "老师今天请假了。", "老大的工作做好了。", "“牢大，帮我查一下”", "老大说了三句话。",
    "今天的会推迟到明天了。", "这里有个老大哥。", "我刚才没叫老大。", "老大是谁？", "好老师来了。",
])
def test_mentions_are_local_only(spoken):
    result = address(spoken, name_choices("牢大"))
    assert result.state == "ignore" and not result.text


def test_custom_alias_unicode_english_and_boundaries():
    names = name_choices("Mayonaka", "晓星, Amy; 阿星")
    assert address("Hey, Ｍａｙｏｎａｋａ! What time is it?", names).text == "What time is it?"
    assert address("hey mayonaka, are you there?", names).text == "are you there?"
    assert address("晓星，告诉我答案。", names).text == "告诉我答案。"
    assert address("Mayonaka is a good name.", names).state == "ignore"
    assert address("I said hey Mayonaka.", names).state == "ignore"
    assert address("MayonakaVoice build", names).state == "ignore"
    assert address("hello Amy, can you read it?", names).text == "can you read it?"
    assert address("阿星。", names).state == "armed"


def test_clipped_english_calls_need_independent_confirmation():
    gate = WakeGate("晓夜")
    short = "Hey maca, can you hear me?"
    for alternate in ("Hey, Mayoaka, can you hear me.", "Hey, Mayo knock, can you hear me."):
        result = gate.check(short, 0, 1, alternate)
        assert result.match == "agreement" and result.text == "can you hear me?"
        assert WakeGate("小禾").check(short, 1, 2, alternate).state == "ignore"
    for alternate in ("", short, "Hey, Monica, can you hear me?",
                      "Hey, Mayoaka, can you see me?", "Hey, Mayoaka, do you have it?",
                      "I called Mayoaka, can you hear me?", "Hey, mayonnaise, can you hear me?"):
        assert gate.check(short, 2, 3, alternate).state == "ignore"
    assert gate.check("Hey maca!", 3, 4, "Hey, Mayoaka!").state == "ignore"


def test_address_requires_a_matching_request_across_name_variants():
    gate = WakeGate("Mayonaka")
    pairs = [("Hey maca", "Hey, myoaka", "can you hear me"),
             ("Hey mako", "Hey, myonaka", "what time is it"),
             ("Mayu kaka", "Maonaka", "can you help me")]
    for first, second, text in pairs:
        heard = first + ", " + text + "?"
        other = second + ", " + text + "."
        decision = gate.check(heard, 0, 1, other)
        assert decision.match == "agreement" and decision.text == text + "?"
        for wrong in ("", heard, second+", can you delete it?", "Hey Monica, "+text+"?",
                      "I heard "+other, "Hey Mako, "+text+"?", "Maika, "+text+"?"):
            assert gate.check(heard, 2, 3, wrong).state == "ignore"
    assert gate.check("Mako, what time is it?", 3, 4, "Myonaka, what time is it?").state == "ignore"


def test_homophone_needs_an_address_or_request(monkeypatch):
    from dot import wake
    monkeypatch.setattr(wake, "_sounds", lambda s: ("xiao", "he") if s in ("小禾", "小荷") else tuple(s))
    gate = WakeGate("小禾", mode="balanced")
    assert gate.check("小荷帮我看一下。", 1, 2).match == "homophone"
    assert gate.check("小荷才露尖尖角。", 3, 5).state == "ignore"
    assert gate.check("小荷，这个名字真好听。", 6, 8).state == "send"
    assert gate.check("听说小禾来了。", 9, 10).state == "ignore"


def test_localized_wake_and_saved_user_name(tmp_path):
    from dot.identity import saved_wake, about_name
    import json
    assert Settings().wake_name == "晓夜"
    assert Settings(language="en").wake_name == "Mayonaka"
    p = tmp_path / "settings.json"
    p.write_text(json.dumps(dict(wake_name="dot", language="en")))
    assert Settings.read(p).wake_name == "Mayonaka"
    assert saved_wake("晓夜", True) == "Mayonaka"
    assert saved_wake("Mayonaka", False) == "晓夜"
    assert saved_wake("原来的自定义词", True) == "原来的自定义词"
    assert about_name("我怎么称呼你？") and about_name("What's your name?")
    assert not about_name("帮我给这个文件重命名。")
    names = name_choices("Mayonaka")
    for utterance in ("我今天想吃宵夜。", "晓夜的电脑在那边。", "宵夜很好吃。", "I asked Mayonaka about it."):
        assert address(utterance, names).state == "ignore"
    for name in ("小夜", "晓夜", "Xiao Ye", "まよなか", "마요나카", "Mayonaka"):
        assert address(name+"，帮我记下来。", names).text == "帮我记下来。"
    for h in ("Hey mayonnaca, what time is it?", "Mayo knocka, can you help me?", "Mayu knocka please help",
              "Hey maunako, what time is it?", "Hey mayonnacle, what time is it?",
              "Hello, mayunako, please read this."):
        assert address(h, names).state == "send"
    for h in ("Mayonnaise, please.", "Mayo knocks on my door.", "Mayo knocka said hello.", "宵夜是什么？",
              "Maunako, what time is it?", "Hey Maunakoala, are you there?",
              "Hey Mayonnaise, can you hear me?", "Hey Monica, can you help?",
              "Hey mayonnacle said to call", "I heard mayonnacle, can you help?"):
        assert address(h, names).state == "ignore"


def test_armed_accepts_one_utterance_by_start_time_or_expires():
    gate = WakeGate("牢大", timeout=5.)
    assert gate.keep_listening("老大。")
    assert gate.keep_listening("老大，请你帮我把。")
    assert not gate.keep_listening("老大，把第一行读出来。")
    assert gate.check("老大！", 0, 1).state == "armed"
    assert gate.check("我有一个很长的问题。", 5.9, 14).text == "我有一个很长的问题。"
    assert gate.check("我在跟同事聊天。", 15, 16).state == "ignore"
    assert gate.check("老大", 18, 19).state == "armed"
    assert gate.check("算了。", 20, 21).state == "cancel"
    assert gate.check("无关内容", 21.1, 22).state == "ignore"
    assert gate.check("牢大！", 24, 25).state == "armed"
    assert gate.check("不要发送。", 30.1, 31).state == "ignore"


def test_closed_gate_never_shows_or_corrects_ambient_speech():
    events = []
    cfg = Settings(proactive=False, wake_name="牢大", review=True, glossary={"测试": "牢大，测试"})
    ctrl = Controller(cfg, lambda tag, value: events.append((tag, value)))
    words = iter(["测试", "老大。", "请你帮我看一下进度。"])
    ctrl.rec = SimpleNamespace(decode=lambda _: SimpleNamespace(text=next(words), language="zh"), close=lambda: None)
    try:
        job = ctrl._new_job("listen")
        make = lambda sec: Capture(np.ones(16000, np.float32), sec, .01)
        assert not ctrl._screen_live(job, make(3))
        assert events == [] and job.screened is None
        assert not ctrl._screen_live(job, make(6))
        assert events == [("armed", 5)]
        cap = make(8)
        assert ctrl._screen_live(job, cap)
        ctrl._transcribe(job, cap)
        assert ("review", ("请你帮我看一下进度。", "zh")) in events
        assert "测试" not in str(events) and "老大" not in str(events)
        assert not any(event == "user" for event, _ in events)
    finally:
        ctrl.close()
