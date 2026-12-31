from pathlib import Path
import wave
import time
from types import SimpleNamespace
import numpy as np
import pytest

from dot.audio import Player, Endpoint, trailing_quiet
from dot.engines import SENSE, trim, RATE, Recognizer


def get_clip(lang="zh"):
    with wave.open(str(SENSE / "test_wavs" / (lang+".wav"))) as f:
        assert f.getframerate() == RATE
        return np.frombuffer(f.readframes(f.getnframes()),"<i2").astype(np.float32)/32768.


def test_player_callback_and_stop():
    player = Player()
    player.current = SimpleNamespace(rate=48000)
    player.buffer.append((np.r_[np.zeros(20),np.ones(100)].astype(np.float32), 0, True))
    out = np.zeros((64,2),np.float32)
    t = SimpleNamespace(outputBufferDacTime=11.01,currentTime=11.)
    status = SimpleNamespace(output_underflow=False)
    before = time.perf_counter()
    player._callback(out,64,t,status)
    assert player.first and player.first >= before+.010
    assert np.all(out[:20]==0) and np.all(out[20:]==1)
    player.stop()
    player._callback(out,64,t,status)
    assert not out.any()
    player.wait(.05)


def test_trim_active_and_silence():
    clip=trim(np.r_[np.zeros(16000), np.ones(1600), np.zeros(16000)],16000)
    assert 1800<len(clip)<3300
    assert 0<np.max(clip)<1
    for invalid in [np.zeros(100),np.zeros(0),np.array([np.nan])]:
        with pytest.raises(ValueError):
            trim(invalid,24000)
    assert trailing_quiet(np.r_[np.ones(1000),np.zeros(1600)])==.1
    with pytest.raises(ValueError):
        trim(np.full(2000,.0007),16000)


def test_queue_gaps_are_distinct_from_device_underruns():
    p = Player(silent_test=True)
    p.current = SimpleNamespace(rate=48000)
    times = SimpleNamespace(outputBufferDacTime=11.01,currentTime=11.)
    status = SimpleNamespace(output_underflow=False)
    out = np.zeros((480,2),np.float32)
    p.buffer.append((np.ones(240,np.float32),0,True))
    p._callback(out,480,times,status)
    p._callback(out,480,times,status)
    assert p.max_gap_ms == 0
    p.buffer.append((np.ones(480,np.float32),0,False))
    p._callback(out,480,times,status)
    assert p.max_gap_ms == 15 and not p.underruns
    assert not out.any()


@pytest.mark.skipif(not SENSE.exists(), reason="Requires installed ASR")
def test_early_result_matches_final_despite_mid_sentence_pauses():
    x=np.pad(get_clip(),(0,16000))
    candidates=[]
    v=Endpoint(320,on_candidate=lambda q:candidates.append((i,q)))
    for i in range(0,len(x),160):
        r=v.feed(x[i:i+160])
        if r:
            break
    assert r and len(candidates)>=2
    assert len(candidates[0][1]) < len(r[0])
    assert np.array_equal(candidates[-1][1],r[0])
    assert .18 <= (i-candidates[-1][0])/16000 <= .21


@pytest.mark.skipif(not SENSE.exists(), reason="Local models are optional for unit tests")
def test_manual_and_auto_capture():
    x = get_clip()
    for manual in (False,True):
        v=Endpoint(320, manual)
        result=None
        for i in range(0,len(x),160):
            result=v.feed(x[i:i+160])
            if result is not None:
                break
        if manual:
            assert result is None
            result=v.finish()
        assert result is not None and len(result[0])>3*RATE
        assert .05 < result[1] < .9
    silent=Endpoint(320, True)
    silent.feed(np.zeros(RATE, np.float32))
    assert silent.finish() is None


@pytest.mark.skipif(not SENSE.exists(), reason="Requires installed ASR")
def test_all_languages():
    rec=Recognizer()
    try:
        for lang in ("zh","en","ja","ko","yue"):
            result=rec.decode(get_clip(lang))
            assert result.text and result.language==lang
        assert rec.decode(np.zeros(RATE,np.float32)).text==""
    finally:
        rec.close()
