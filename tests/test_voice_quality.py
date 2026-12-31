"""Strict local evaluation must fail closed on gaps, duplicates and reference leakage."""
from dataclasses import replace
from pathlib import Path
import json
import wave

import numpy as np
import pytest

from dot import voicepack
from tools.voice_quality import (Clip, aggregate_errors, digest_pcm, independent, listening_gate,
                                 machine_gate, robust_fit, speech_quality)
from tools.fit_voice import candidate
from tools.evaluate_voice import measured_audio, save_pair


def clips(n=36):
    return [Clip(Path(f"recording-{i:02}.wav"), f"语音质量检验第{i:02}个例句", f"room{i%3}", f"pcm-{i}",
                 12., 10., 195., np.array([1.,.02*(i%7),0.,0.]),
                 np.full((1,256,1), 1+i*.001, np.float32))
            for i in range(n)]


def test_rejects_overlapping_material_despite_names_and_levels():
    x = np.tile([0, .25, -.5, .25], 8000)
    assert digest_pcm(x) == digest_pcm(np.pad(x*.5,(22,34)))
    tri = clips()
    fresh = [replace(tri[-1], session="foreign session")]
    assert independent(tri[:-1], fresh)
    with pytest.raises(ValueError, match="Duplicated audio"):
        independent(tri, fresh)
    with pytest.raises(ValueError, match="recording session"):
        independent(tri[:3], tri[3:])
    with pytest.raises(ValueError, match="transcript"):
        independent(tri[:-1], [replace(fresh[0], text=tri[0].text+"。")])


def test_acoustics_reject_clipping_silence_and_non_speech_levels():
    sr = 16000
    x = np.zeros(sr*6, np.float32)
    with pytest.raises(ValueError, match="low level"):
        speech_quality(x, sr)
    x[sr:-sr] = np.sin(np.arange(sr*4)*2.*np.pi*177/sr)*.25
    assert 3.9 <= speech_quality(x, sr)["active_seconds"] <= 4.1
    with pytest.raises(ValueError, match="Clipped"):
        speech_quality(x*7, sr)
    with pytest.raises(ValueError, match="DC"):
        speech_quality(x+.02, sr)
    x[100] = np.nan
    with pytest.raises(ValueError, match="finite"):
        speech_quality(x, sr)
    with pytest.raises(ValueError, match="synthesis"):
        measured_audio(x, sr, Path(), "", None)


def test_fit_uses_only_admitted_data_and_exports_no_transcripts_or_hash_list(tmp_path):
    ref = clips()
    ref[-1] = replace(ref[-1], template=np.full((1,256,1), 40., np.float32))
    proto, f0 = robust_fit(ref)
    assert f0 == 195 and 1 < proto.mean() < 1.04
    result = candidate(ref, "新声音", "zh", directory=tmp_path)
    assert result.key.startswith("profile:") and result.meta["approx"] is True
    assert result.meta["reference_clips"] == len(ref) and result.meta["reference_seconds"] == 360
    assert candidate(ref, "新声音", "zh", directory=tmp_path) == result
    assert np.array_equal(voicepack.read(result.path).vector(), proto)
    assert not any(c.text.encode() in result.path.read_bytes() for c in ref)
    assert not json.loads((result.path.parent / "fit.json").read_bytes())["neural_weights_trained"]
    with pytest.raises(ValueError, match="180 active seconds"):
        robust_fit(ref[:12])
    with pytest.raises(ValueError, match="Duplicate"):
        robust_fit(ref + [ref[0]])
    ref[-1] = replace(ref[-1], speaker=np.array([0.,0.,1.,0.]))
    with pytest.raises(ValueError, match="Review possible"):
        robust_fit(ref)


def test_machine_gate_rejects_weakest_conditions_even_with_clear_speech():
    ref = clips()
    generated = [replace(c, audio_hash="answer"+str(i)) for i,c in enumerate(ref)]
    texts = [c.text for c in ref]
    others = np.eye(4)[1:]
    def score(g=generated, other=others, rec=texts):
        return machine_gate(ref, g, other, texts, rec, "zh")
    assert score()["machine_pass"]
    assert not score(ref)["checks"]["unique_audio"]
    assert not score([replace(c, pitch=260.) for c in generated])["checks"]["pitch"]
    assert not score(other=np.eye(4))["checks"]["separation"]
    assert not score(rec=texts[:-1]+[""])["machine_pass"]
    generated[0] = replace(generated[0],speaker=np.array([0.,1.,0.,0.]))
    result = score()
    assert not result["checks"]["similarity"] and not result["machine_pass"]
    assert aggregate_errors(["第一句","OK"],["第一句。","ok"]) == (0., 0.)
    with pytest.raises(ValueError):
        score(rec=texts[:-1])


def test_votes_are_independent_complete_and_candidate_bound():
    cases = [f"trial-{i}" for i in range(30)]
    rows = [dict(listener=f"listener-{j}", case=i, similarity=5, naturalness=5, intelligibility=5,
                 artifact=False) for j in range(5) for i in cases]
    assert listening_gate(rows, cases)
    assert not listening_gate(rows[:-1], cases)
    assert not listening_gate(rows + [rows[0]], cases)
    assert not listening_gate(rows, cases[:-1]+["other"])
    assert not listening_gate([dict(r, similarity=4) for r in rows], cases)
    assert not listening_gate([dict(r, listener="same") for r in rows], cases)
    assert not listening_gate([dict(rows[0], artifact=True)] + rows[1:], cases)
    assert not listening_gate([dict(rows[0], intelligibility=True)] + rows[1:], cases)


def test_blind_examples_have_matched_levels_and_no_identifying_names(tmp_path):
    t = np.arange(48000)/16000
    first, second = .02*np.sin(t*220*2*np.pi), .3*np.sin(t*305*2*np.pi)
    assert save_pair(tmp_path, first, second) in ("A","B")
    assert sorted(path.name for path in tmp_path.iterdir()) == ["A.wav","B.wav"]
    levels = []
    for f in tmp_path.iterdir():
        with wave.open(str(f), "rb") as w:
            assert w.getframerate() == 16000 and w.getnchannels() == 1
            levels.append(np.std(np.frombuffer(w.readframes(w.getnframes()),"<i2")))
    assert abs(levels[1]-levels[0]) < 2
