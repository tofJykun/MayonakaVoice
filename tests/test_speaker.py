import base64
import sys
from types import SimpleNamespace
import numpy as np
import pytest

from dot.settings import Settings
from dot.speaker import DIM, MODEL, Enrollment, Speaker, seal, unseal
from dot.engines import ASR_HOME
from dot import audio


@pytest.mark.skipif(sys.platform!="win32", reason="DPAPI is specific to Windows")
def test_current_user_profile_roundtrip_and_integrity(tmp_path):
    x = np.random.default_rng(12).normal(size=DIM).astype(np.float32)
    encrypted = seal(x)
    assert len(encrypted)>100 and not base64.b64encode(x.tobytes()).decode() in encrypted
    cfg = Settings(speaker_profile=encrypted,speaker_filter=True,speaker_threshold=.6)
    path = tmp_path / "profile.json"
    cfg.save(path)
    saved = Settings.read(path)
    assert saved.speaker_filter and saved.speaker_threshold == .6
    assert np.allclose(unseal(saved.speaker_profile),x/np.linalg.norm(x))
    assert encrypted not in repr(cfg)
    damaged = bytearray(base64.b64decode(encrypted))
    damaged[len(damaged)//2] ^= 1
    with pytest.raises((OSError,ValueError)):
        unseal(base64.b64encode(damaged))
    for v in (np.zeros(DIM),np.ones(DIM+1),np.full(DIM,np.nan)):
        with pytest.raises(ValueError):
            seal(v)


def test_enrollment_cancelled_before_capture(monkeypatch):
    monkeypatch.setattr(audio.Microphone,"capture",lambda *a,**kw:pytest.fail("microphone was opened"))
    task=Enrollment("")
    task.cancel.set()
    task.run()
    assert task.done.is_set() and not task.profile and not task.error


def test_enrollment_short_and_dropped(monkeypatch):
    for result,reason in ((None,"too_short"),(SimpleNamespace(overflows=1),"overflow")):
        monkeypatch.setattr(audio.Microphone,"capture",lambda *a,**kw:result)
        task=Enrollment("")
        task.run()
        assert task.done.is_set() and not task.profile and task.error==reason


@pytest.mark.skipif(not (ASR_HOME/MODEL).is_file(),reason="Needs the local speaker model")
def test_too_short_and_silence_are_rejected():
    s=Speaker()
    assert not s.matches(np.ones(8000),"",.5)
    with pytest.raises(ValueError,match="too_short"):
        s.enroll(np.zeros(90000,dtype=np.float32))
