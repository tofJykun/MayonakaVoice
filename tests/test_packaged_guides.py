"""Exercise the actual bilingual examples, with no chat, device or voice downloads."""
from pathlib import Path
import re

import pytest

from dot import delivery, reading_guide
from dot.settings import Settings


DOCS = Path(__file__).resolve().parents[1] / "docs"


def example_lines():
    for filename in ("VOICE-GUIDE.md", "SYMBOL-READING.md"):
        source = (DOCS / filename).read_text("utf-8")
        for code in source.splitlines():
            if code.startswith("[["):
                yield code


@pytest.mark.parametrize("casual", (False, True))
@pytest.mark.parametrize("voice", ("kokoro:3", "kokoro:92"))
def test_shipped_voice_examples_preserve_the_visible_sentence_and_the_cues(voice, casual):
    lines = list(example_lines())
    assert len(lines) >= 12
    assert "[[v]]先取三的平方根||再除以四。" in lines
    assert "[[v]]先把三除以四||再取平方根。" in lines
    for code in lines:
        en = code.endswith(".")
        cfg = Settings(voice=voice, casual=casual, full=True, language="en" if en else "zh")
        cfg._chat_cues = True
        raw = re.sub(r"\[\[[^\]]+\]\]", "", code)
        expected = re.sub(r"[~|*]", "", raw)
        text, tone = delivery.spoken_reply(code, cfg)
        assert delivery.style_tag(code)[1] == expected
        # Full-reading mode inserts one pause space after a Chinese sentence.
        assert text.replace("。 ", "。") == expected
        guide = delivery.read_guide(code, cfg)
        assert guide and len(guide.following) + 1 == code.count("[[v")
        pieces = list(delivery.phrases(text, cfg, tag=tone, fast=False, guide=guide))
        assert "".join(p[0] for p in pieces).replace(" ", "") == text.replace(" ", "")
        assert sum(p[3].boundary_ms == 145 for p in pieces) == raw.count("||")
        spans = [p[0][slice(*p[3].focus)] for p in pieces if p[3].focus]
        assert spans == re.findall(r"\*([^*]+)\*", raw)
        cfg._chat_cues = False
        assert delivery.read_guide(code, cfg) is None
        assert delivery.spoken_reply(code, cfg)[0] == text


@pytest.mark.parametrize("en", (False, True))
def test_copy_guides_to_new_windows_location_and_send_only_one_current_path(tmp_path, monkeypatch, en):
    base = tmp_path / "新电脑 Voice" / "MayonakaVoice"
    docs = base / "docs"
    docs.mkdir(parents=True)
    monkeypatch.setattr(reading_guide, "ROOT", base)
    for rule in reading_guide.RULES:
        source = DOCS / rule.file
        content = source.read_text("utf-8")
        assert all(title in content for title in rule.title)
        (docs / rule.file).write_bytes(source.read_bytes())
    old = 0
    for bit in (2, 1, 4, 2, 2, 2, 4, 1):
        new = old ^ bit
        notice = reading_guide.request(old, new, en)
        assert str(DOCS) not in notice
        paths = [r.file for r in reading_guide.RULES if str(docs / r.file) in notice]
        assert paths == [r.file for r in reading_guide.RULES if bit == r.bit and new & bit]
        old = new
    assert old == 0
