"""Deterministic, tiny, offline tests. No speaker weights required."""
from __future__ import annotations

import itertools
from threading import Event

import numpy as np
import pytest

from dot import voicepack as vp
from dot.semantic import next_token, semantics, waveform, pronounce_ids


def dictionary():
    keys = ("".join(k) for k in itertools.product("abcdefghijklmnopqrstuvwxyz", repeat=3))
    table = {next(keys): [1, 2, 3, 4, 5, 6] for _ in range(402)}
    table.update({p: i for i, p in enumerate(".,!?")})
    return table


def gsv(tmp_path):
    one, two = tmp_path/"one", tmp_path/"two"
    one.write_bytes(b"a"*1_000_004)
    two.write_bytes(b"b"*1_000_010)
    return vp.write(vp.folder(tmp_path)/"dual.voma", dict(id="gsv:staged", group="custom",
                    zh="样本", en="Test", kind="gsv", architecture="v2Pro", sample_rate=32000,
                    cache_layout="bounded", phones=list(range(6)), codes=list(range(7)),
                    syllables=dictionary()), model=(one, two), vector=np.ones(256))


def test_gsv_roundtrip_in_one_voice_and_integrity(tmp_path):
    pack = gsv(tmp_path)
    assert vp.scan(tmp_path)[1] == [] and pack.meta["semantic_bytes"] == 1_000_004
    with pack.verify().open("rb") as f:
        f.seek(pack.offset+pack.meta["semantic_bytes"]-2)
        assert f.read(4) == b"aabb"
    with pack.path.open("r+b") as f:
        f.seek(-5, 2)
        f.write(b"c")
    vp.clear()
    with pytest.raises(ValueError, match="checksum"):
        vp.read(pack.path).verify()


@pytest.mark.parametrize("key,value", [
    ("phones", [1, 2, 3, 4, 732]), ("codes", [1, 2, 3, 4, 1024]),
    ("codes", [False]*6), ("semantic_bytes", 100), ("semantic_bytes", 1_999_999),
    ("cache_layout", "other"), ("sample_rate", 24000), ("architecture", "arbitrary"),
    ("syllables", {}), ("id", "rvc:staged"), ("embedding", ""),
])
def test_gsv_reject_invalid_headers(tmp_path, key, value):
    meta = gsv(tmp_path).meta.copy()
    meta[key] = value
    with pytest.raises(ValueError):
        vp._validate(meta)


class FakeDecoder:
    def __init__(self, bounded):
        self.bounded = bounded
        self.n = self.capacity = 0
        self.seen = []
        self.calls = 0

    def run(self, outputs, data):
        step = self.calls
        self.calls += 1
        assert outputs == ["logits", "present"]
        size = len(data["tokens"])
        if not step:
            self.n = size
            assert data["past"].shape == (48, 1, 512)
            assert np.all(data["mask"][:, 0] == -10000.)
            assert np.all(data["mask"][:5, -5:] == -10000.)
        else:
            used = self.n + step - 1
            assert data["mask"].shape == (1, used+1) and size == 1
            assert list(data["past"][0, :used, 0]) == self.seen
            if self.bounded:
                self.capacity = self.capacity or data["past"].shape[1]
                assert self.capacity == data["past"].shape[1] and self.capacity > used
                assert not np.any(data["past"][:, used:, :])
            else:
                assert data["past"].shape[1] == used
        scores = np.full(1025, -10., np.float32)
        scores[1024 if step == 6 else 8+step] = 100.
        self.seen.extend([step + 1] * size)
        return scores, np.full((48, size, 512), step+1, np.float32)


@pytest.mark.parametrize("bounded", [True, False])
def test_cache_never_reads_outside_prefix_and_stops(bounded):
    engine = FakeDecoder(bounded)
    rng = np.random.default_rng(5)
    args = (engine, [2, 3], [1]*5, [3, 4, 5], rng)
    assert semantics(*args, bounded=bounded) == [8, 9, 10, 11, 12, 13]
    stop = Event()
    stop.set()
    with pytest.raises(InterruptedError):
        semantics(*args, cancelled=stop, bounded=bounded)
    assert engine.calls == 7


def test_bad_decoder_state_does_not_continue():
    from types import SimpleNamespace
    engine = SimpleNamespace(run=lambda n, d: [np.zeros(1025), np.empty((48, 1, 512), np.float32)])
    rng = np.random.default_rng(1)
    with pytest.raises(ValueError, match="cache"):
        semantics(engine, [2, 3], [1]*5, [3, 4, 5], rng, bounded=True)
    with pytest.raises(ValueError, match="scores"):
        next_token(np.full(1025, np.nan), [], rng, 1, 0)
    with pytest.raises(RuntimeError, match="audio"):
        waveform(engine, [3, 4, 5], [1, 2], rng)


def test_chinese_phoneme_table(monkeypatch):
    from dot.wake import _pinyin
    if _pinyin() is None:
        pytest.skip("Optional pinyin package")
    table = {k: [i*10+j for j in range(6)] for i,k in enumerate(("ni","hao","ma"),1)}
    table.update({"?": 6, ".": 2})
    words = pronounce_ids("你好吗？", table)
    assert len(words) == 7 and words[::2] == [10, 20, 30, 6]
    with pytest.raises(ValueError, match="readable"):
        pronounce_ids("。", table)
    with pytest.raises(ValueError, match="Unsupported"):
        pronounce_ids("天气晴朗", table)


def test_contextual_jiefa_keeps_surnames_and_other_readings():
    from dot.wake import _pinyin
    if _pinyin() is None:
        pytest.skip("Optional pinyin package")
    from dot.niao import syllables
    from dot.semantic import pronounce_units
    from pypinyin import lazy_pinyin, Style

    text = "姓解,解法官,解法医,押解,浑身解数,解法,两种解法."
    before = lazy_pinyin(text, style=Style.TONE3)
    expected = [("xie",4)] * 3 + [("jie",4),("xie",4),("jie",3),("jie",3)]
    assert [unit for char,unit in zip(text,syllables(text),strict=True) if char=="解"] == expected
    stems = ("xing","jie","xie","fa","guan","yi","ya","hun","shen","shu","liang","zhong")
    table = {k:[10*i+j for j in range(6)] for i,k in enumerate(stems,1)}
    table.update({",":1, ".":2})
    result = [unit for char,unit in pronounce_units(text,table) if char=="解"]
    assert result == [[table[k][0],table[k][tone]] for k,tone in expected]
    assert lazy_pinyin(text, style=Style.TONE3) == before
