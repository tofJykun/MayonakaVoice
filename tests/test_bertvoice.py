from types import SimpleNamespace
import threading
import zlib

import numpy as np
import pytest

from dot import bertvoice, library, voicepack as vp
from dot.semantic import _numbers


def words():
    symbols = {k:i for i,k in enumerate(("!", "?", ",", ".", "EY1", "UNK", "停", "空", "ㅇ",
                                                "ㅏ", "ㄴ", "ㅕ", "ㅣ", "ㅓ", "ㅎ", "ㄱ", "ㅁ"))}
    return {"vocab": {"hi": 5, "what": 10, "##ever": 11, "?": 18, "yes": 9},
            "symbols": symbols, "words": {"hi": chr(270)+chr(273),
                                  "whatever": chr(286)+chr(258)+chr(260)}}


def test_non_autoregressive_text_alignment():
    tokens, phones, counts = bertvoice.prepare("hi whatever?", "en", words())
    assert tokens.tolist() == [101,5,10,11,18,102]
    assert counts.tolist() == [1,4,4,2,1,1]
    assert phones.tolist() == [[732,14,734,17,734,30,734,2,734,4,734,1,733]]
    assert phones.size == counts.sum()
    for value in ("안녕", "안녕하세요.", "안녕하세요? 오늘은 좋아요."):
        ids, p, c = bertvoice.prepare(value, "ko", words())
        assert ids.tolist()==[101,0,102] and c.sum()==p.size and np.all(p[0,2:-1:2]==734)


@pytest.mark.parametrize("source,expected", [
    ("明天10:30见", "明天十点三十分见"), ("2026年12月30日", "二零二六年十二月三十日"),
    ("02:05", "二点零五分"), ("8:00", "八点整"), ("1001", "一千零一"),
    ("10200", "一万零二百"), ("12.5%", "百分之十二点五"), ("0021", "零零二一"),
    ("10010", "一万零一十"), ("10012", "一万零一十二"), ("101012", "十万一千零一十二"),
    ("10:10", "十点十分"), ("100000", "十万"),
    ("13800138000", "一三八零零一三八零零零"),
])
def test_chinese_quantities(source, expected):
    assert _numbers(source) == expected


def test_english_numeric_and_spelling():
    assert bertvoice.english_number(108) == "one hundred eight"
    assert bertvoice.english_number(2017) == "two thousand seventeen"
    assert bertvoice.subwords("whatever",words()["vocab"]) == [10,11]
    assert bertvoice.subwords("wherever",words()["vocab"]) == [100]
    with pytest.raises(ValueError):
        bertvoice.prepare("?", "en", words())


def test_bad_expansion_rejected_before_large_allocation():
    rng = np.random.default_rng(2)
    x = np.zeros((1,385,32),np.float32)
    assert bertvoice.expand(x,1.08,rng).shape == (1,192,32)
    x[0,-1] = 90
    with pytest.raises(ValueError,match="duration"):
        bertvoice.expand(x,1.08,rng)
    x[0,0] = np.nan
    with pytest.raises(ValueError,match="prior"):
        bertvoice.expand(x,1.08,rng)


def test_bvp_cancel_before_inference():
    stop = threading.Event()
    stop.set()
    voice = object.__new__(bertvoice.Voice)
    with pytest.raises(InterruptedError):
        voice.speak("Hello",cancelled=stop)


@pytest.mark.parametrize("payload", [b"", zlib.compress(b"{}"), zlib.compress(b"{}")+b"x",
                                     zlib.compress(b" "*10_490_000)])
def test_junk_or_oversized_dictionary(tmp_path,payload):
    path = tmp_path/"test.voma"
    path.write_bytes(payload)
    pack = SimpleNamespace(verify=lambda:path,offset=0,meta={"blocks":[len(payload)]})
    with pytest.raises((ValueError,zlib.error)):
        bertvoice.lexicon(pack)


def test_bundle_blocks_checked_without_loading_models(tmp_path):
    blocks=[100000,100000000,10000000,90000000]
    meta = dict(version=1,kind="bvp",id="bvp:local",zh="语音",en="Speech",group="custom",
                architecture="BertVITS2pp",lang="en",sample_rate=44100,blocks=blocks,
                sha256="0"*64,size=sum(blocks))
    vp._validate(meta)
    for field,bad in (("size",sum(blocks)+1),("id","profile:local"),("sample_rate",48000),
                      ("blocks",blocks[:-1]),("blocks",[True,*blocks[1:]]),("blocks",blocks[::-1])):
        with pytest.raises(ValueError):
            vp._validate(dict(meta,**{field:bad}))
    for lang in ("zh","en","ja","ko"):
        assert library.recipe(tmp_path,"bvp:local",lang) == ("bvp:local",None)
