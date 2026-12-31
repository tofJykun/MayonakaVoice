"""Optional phrase guidance never supplies words or a second Codex request."""
import pytest

from dot.settings import Settings
from dot.delivery import complete_opening, early_phrase, phrases, read_guide, spoken_reply, style_tag
from dot.phrasing import checked_hint, group_mandarin

HEADER = "[[tone=warm]][[read=这句话|*值得*|想一想]]"
BODY = "这句话值得想一想。"
VOICE = "gsv:local"


def render(answer, **changes):
    cfg = Settings(**dict(dict(casual=True, phrase_flow=True, voice=VOICE), **changes))
    text, tone = spoken_reply(answer, cfg)
    return list(phrases(text,cfg,fast=False,tag=tone,guide=read_guide(answer,cfg)))


def test_checked_hint_keeps_only_a_span_into_the_authoritative_text():
    cfg = Settings(casual=True, phrase_flow=True)
    answer = HEADER+BODY+"先把手里的事情做完。"
    cue = read_guide(answer,cfg)
    assert cue.breaks == (3,5) and cue.focus == (3,5)
    assert cue.text == BODY[:-1]
    assert not read_guide(HEADER+BODY,Settings(casual=True))
    assert read_guide(HEADER+BODY,Settings(phrase_flow=True)) == cue
    assert not read_guide(HEADER+BODY,Settings(phrase_flow=True,casual=True,habits=True))
    assert style_tag(answer) == ("warm", BODY+"先把手里的事情做完。")
    assert complete_opening(answer) == BODY
    assert early_phrase(answer) == BODY
    for end in range(1,len(HEADER)+1):
        assert not style_tag(HEADER[:end],partial=True)[1]
        assert not early_phrase(HEADER[:end])


@pytest.mark.parametrize("payload",["别的内容","这句话||值得|想一想","这句话|值得|想一想|",
    "这句话|*值得|想一想","*这句话*|*值得*|想一想","这句话|值2得|想一想","这句话|值得|想一想。",
    "x"*1000,"一|"*110,"这句话|值得|想一想|注意","这句话|值得|[想一想]"])
def test_malformed_hints_cannot_supply_spoken_content(payload):
    assert checked_hint(payload,BODY) is None
    answer = "[[read="+payload+"]]"+BODY
    assert "".join(p[0] for p in render(answer)) == BODY


def test_whole_short_phrases_and_one_scope_for_emphasis():
    source = HEADER+BODY+"今天怎么样？"
    chunks = render(source)
    assert chunks[0][0] == BODY
    assert chunks[0][3].name == "warm" and chunks[0][3].gain > render(BODY, tone="warm")[0][3].gain
    assert chunks[-1][3].name == "question"
    assert len(render(BODY,phrase_flow=False)) == 2
    assert render(HEADER+BODY,prosody=False)[0][3].name == "neutral"
    assert render(HEADER+BODY,tone="calm")[0][3] == render(BODY,tone="calm")[0][3]
    for text in (BODY,"事实上这句话值得想一想。","这个问题确实值得仔细想一想。"):
        parts = render(text)
        assert "".join(p[0] for p in parts) == text
        assert any("值得" in p[0] and "想一想" in p[0] for p in parts)
        if "这句" in text:
            assert any("这句话" in p[0] for p in parts)


def test_reflow_preserves_punctuation_and_protects_existing_numeric_boundaries():
    for text in ("你看，这个道理值得我们每个人都认真想一想。","这道题有两种解法，你更喜欢哪一种？",
                 "大家先看一看到底有多少种解法值得认真地研究一下。","想一想"+"认真地努力"*10+"想一想。"):
        before=render(text,phrase_flow=False)
        after=render(text)
        assert "".join(p[0] for p in before) == "".join(p[0] for p in after)
        assert all(p[0] not in ("值得","得","想","一") for p in after)
        assert max(len(p[0]) for p in after) <= 17
    mixed="请在下午10:35检查Python版本3.12.4。"
    assert render(mixed) == render(mixed,phrase_flow=False)
    for protocol, language in (("google:abc","zh"),("volc:1","zh"),(VOICE,"ja"),(VOICE,"ko")):
        original=[(BODY[:4],protocol,language),(BODY[4:],protocol,language)]
        assert group_mandarin(BODY,original) is original


def test_settings_persist_only_a_boolean(tmp_path):
    file = tmp_path/"cfg.json"
    assert Settings.read(file).phrase_flow is False
    Settings(phrase_flow=True).save(file)
    assert Settings.read(file).phrase_flow is True
    file.write_text('{"phrase_flow":"false"}')
    assert Settings.read(file).phrase_flow is False


@pytest.mark.parametrize("text,phrase", [
    ("他们都认为这种做法值得考虑。","这种做法"),
    ("那句话应该连起来读会不会更好？","连起来"),
    ("我们都认为这句话值得想一想。","这句话"),
])
def test_compound_boundaries(text,phrase):
    assert any(phrase in p[0] for p in render(text))


def test_protocol_is_bounded_and_changes_the_semantic_input_and_emphasis(monkeypatch):
    import dot.phrasing as flow
    params = {"version":1, "languages":["zh"], "features":["tone","groups","focus"],
              "max_han": 8, "focus_rate": 950, "focus_gain": 1020}
    def route(_):
        return flow.speech_protocol({"speech_protocol":params})
    monkeypatch.setattr(flow, "voice_protocol", route)
    text = "这句话确实值得想一想。"
    small = render(text)
    params["max_han"] = 12
    assert len(small) > 1 and len(render(text)) == 1
    assert "".join(p[0] for p in small) == text
    part = render(HEADER+BODY, casual=False)[0][3]
    ordinary = render(BODY, tone="warm")[0][3]
    assert part.rate == pytest.approx(.95*ordinary.rate)
    assert part.gain == pytest.approx(1.02*ordinary.gain)
    params["features"] = ["groups"]
    assert render(HEADER+BODY) == render(BODY)
    params["features"] = ["tone"]
    assert render(HEADER+BODY) == render("[[tone=warm]]"+BODY,phrase_flow=False)


@pytest.mark.parametrize("overrides", [
    {"version":True}, {"languages":["en"]}, {"features":["focus"]}, {"features":["groups"]*2},
    {"features":[{}]}, {"features":["run"]}, {"max_han":True}, {"max_han":17}, {"max_han":7},
    {"focus_rate":929}, {"focus_rate":1001}, {"focus_gain":999}, {"focus_gain":1121},
    {"prompt":"not allowed"}, {"voice_path":"x"},
])
def test_reject_untrusted_protocol_fields_at_import(overrides, tmp_path):
    import numpy as np
    from dot import voicepack as vp
    meta = dict(id="profile:read",group="custom",zh="朗读",en="Reader",f0=143,order=3,
                speech_protocol={"version":1,"languages":["zh"],"features":["groups"],**overrides})
    with pytest.raises(ValueError,match="speech"):
        vp.write(tmp_path/"bad.voma", meta, vector=np.ones(256))
    assert not (tmp_path/"bad.voma").exists()


@pytest.mark.parametrize("en",[False,True])
def test_rule_snapshots_are_complete_and_reversible_in_any_order(en):
    from dot.reading_guide import request, RULES
    for old in range(8):
        for rule in RULES:
            new = old ^ rule.bit
            message = request(old, new, en)
            assert message.count(".md") == int(bool(new & rule.bit))
            assert (rule.file in message) == bool(new & rule.bit)
            assert rule.title[en] in message
            active = (", " if en else "、").join(r.title[en] for r in RULES if new & r.bit)
            assert (("Active rules now: " + (active or "none") + ".") if en
                    else ("现在生效的规则为" + (active or "无") + "。")) in message
            if not new & rule.bit:
                assert rule.stop[en] in message
            assert request(old, new, en) == message
        for invalid in (old,old^3,old^7,9,True,-1):
            with pytest.raises(ValueError):
                request(old, invalid, en)
