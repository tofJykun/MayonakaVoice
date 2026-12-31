from dot.settings import Settings, voices, DEFAULT_VOICE, SPEAKERS
import numpy as np
import pytest
from dot.tone import embedding, spectrogram


@pytest.mark.parametrize("requested, work, casual", [
    (0, 544, 288), (224, 224, 224), (320, 320, 320), (480, 480, 480), (672, 672, 672),
])
def test_endpoint_preserves_manual_pause_choices(requested, work, casual):
    cfg = Settings(silence_ms=requested)
    assert cfg.endpoint_ms == work
    cfg.casual = True
    assert cfg.endpoint_ms == casual


def test_pref_roundtrip(tmp_path):
    path = tmp_path / "data/settings.json"
    cfg = Settings(language="en", voice="kokoro:58", last_thread="a",glossary={"新":"旧"})
    cfg.save(path)
    assert cfg == Settings.read(path)
    path.write_text("bad",encoding="utf-8")
    assert Settings.read(path) == Settings()
    path.write_text('{"voice":"missing","volume":1000,"glossary":null}',encoding="utf-8")
    c = Settings.read(path)
    assert c.voice==DEFAULT_VOICE and c.volume==100 and c.glossary=={}


def test_offline_voices_only(tmp_path):
    assert len(SPEAKERS)==103
    assert voices(True)["kokoro:3"].startswith("Chinese F")
    path = tmp_path/"pref.json"
    cfg = Settings(voice="fish:kobe")
    cfg.save(path)
    assert Settings.read(path).voice==DEFAULT_VOICE
    assert all(v.split(":")[0] in ("kokoro","melo","rvc","openvoice","yue","sovits","cast","fanchen",
                                   "piper","profile","niao","gsv","bvp") for v in voices())


def test_tone_formats(tmp_path):
    profile=tmp_path/"tone.npy"
    np.save(profile, np.zeros((1,256,1), dtype=np.float32))
    assert embedding(profile).shape==(1,256,1)
    np.save(profile, np.zeros((2,256,1), dtype=np.float32))
    with pytest.raises(ValueError):
        embedding(profile)
    s=spectrogram(np.ones(22050,np.float32),22050)
    assert s.shape==(1,86,513) and abs(s[0,0,0]-512)<.01
