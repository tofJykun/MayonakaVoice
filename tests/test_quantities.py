"""Numbers are expanded only at the local reader boundary."""
from types import SimpleNamespace

import pytest

from dot.engines import Synthesizer
from dot.quantities import expand
from dot.speech_text import chunks, for_speech, reading_language, speech_plan


@pytest.mark.parametrize("source, expected", [
    ("We have 10 minutes.", "We have ten minutes."),
    ("There are 32 errors.", "There are thirty two errors."),
    ("75% left", "seventy five percent left"),
    ("-3.05 %", "minus three point zero five percent"),
    ("Use port 8080.", "Use port eight thousand eighty."),
    ("1,200 items", "one thousand two hundred items"),
    ("0012", "zero zero one two"),
    ("02:05", "two oh five"),
    ("00:00", "midnight"),
    ("12:00 pm", "twelve P M"),
    ("9:15 AM", "nine fifteen A M"),
    ("The meeting is at 3:00.", "The meeting is at three o'clock."),
    ("v2.0.1 or v3.14?", "v two dot zero dot one or v three point one four?"),
    ("$1 and €2.50", "one dollar and two point five zero euros"),
    ("21st, 32nd, 3rd, 12th, 20th", "twenty first, thirty second, third, twelfth, twentieth"),
    ("2026-12-30", "December thirtieth, two thousand twenty six"),
    ("+1,234,567", "plus one million two hundred thirty four thousand five hundred sixty seven"),
    (".5", "zero point five"),
    ("10kg", "ten kg"),
    ("A2B", "A two B"),
])
def test_local_english(source, expected):
    assert expand(source, "en") == expected


@pytest.mark.parametrize("source, expected", [
    ("剩余电量为75%。", "剩余电量为百分之七十五。"),
    ("明天上午10:30见。", "明天上午十点三十分见。"),
    ("8:05 和 09:00", "八点零五分 和 九点整"),
    ("温度为−3.5度。", "温度为负三点五度。"),
    ("还剩10分钟。", "还剩10分钟。"),
    ("今天是12月30日。", "今天是12月30日。"),
    ("2026年12月30日", "二零二六年12月30日"),
    ("2026/12/30", "二零二六年12月30日"),
    ("计划完成了 0.25 %", "计划完成了 百分之零点二五"),
    ("费用是$1,200。", "费用是一千二百美元。"),
    ("型号1.2.3", "型号一点二点三"),
])
def test_local_mandarin(source, expected):
    assert expand(source, "zh") == expected


def test_never_convert_large_ids_to_int_or_change_other_languages():
    assert expand(for_speech("Wait .5 seconds."), "en") == "Wait zero point five seconds."
    assert expand("9"*5000, "en").split() == ["nine"]*5000
    assert expand("12:20", "ja") == "12:20"
    assert expand("No digits", "en") == "No digits"
    assert "February" not in expand("2023-02-29", "en")
    assert expand("42", "zh") == "42"


def test_short_numeric_reply_keeps_the_users_language_and_choice():
    for lang in ("zh", "en", "ja", "ko", "yue"):
        assert reading_language("42。", lang) == lang
    assert reading_language("32 results.", "zh") == "en"
    assert reading_language("42.", "zh", preferred="en") == "en"
    assert reading_language("75%.") == "en"


def test_local_reader_gets_expansion_but_plan_and_other_backends_keep_original():
    text = for_speech("We have 10 minutes.")
    assert speech_plan(text, "kokoro:3") == [(text, "kokoro:3", "en")]
    reader = SimpleNamespace(num_speakers=2, generate=lambda **kw: kw)
    for family in ("kokoro", "melo", "other"):
        result = Synthesizer._generate(None, reader, family, 1, text, "en", 1.08)
        assert result == dict(sid=1, speed=1.08, text=text if family == "other" else "We have ten minutes.")


@pytest.mark.parametrize("quantity", ["$1,200.25", "−0.013%", "12:15", "2.0.1", "2026-12-30"])
def test_streaming_keeps_each_quantity_whole(quantity):
    for start in range(3, 27):
        source = "现" * start + quantity + "需要继续检查一下。"
        parts = chunks(source, fast=False)
        assert "".join(parts) == source
        assert sum(quantity in p for p in parts) == 1
