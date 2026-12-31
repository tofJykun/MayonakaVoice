import hashlib
from types import SimpleNamespace
import pytest

from tools import samples


def test_resume_checks_the_bytes(tmp_path):
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"original")
    row = {"voice": "v", "runtime_id": "r", "file": wav.name, "voice_id": "a"}
    receipt = dict(row, wav_sha256=hashlib.sha256(wav.read_bytes()).hexdigest())
    assert samples.matches_preview(row, receipt, wav)
    assert not samples.matches_preview(row, dict(receipt, runtime_id="other"), wav)
    assert not samples.matches_preview(row, dict(receipt, voice_id="b"), wav)
    wav.write_bytes(b"replaced")
    assert not samples.matches_preview(row, receipt, wav)


def test_resume_releases_once_after_a_low_memory_signal(monkeypatch, tmp_path):
    record = []
    synth = SimpleNamespace(engines={"unused": object()}, refresh_voices=lambda: record.append("released"))
    row = {"file": "a.wav"}

    def generate(*_):
        record.append("synthesis")
        if len(record) == 1:
            raise samples.SpeechMemoryLow()
        (tmp_path / row["file"]).write_bytes(b"new")

    monkeypatch.setattr(samples, "render", generate)
    monkeypatch.setattr(samples, "OUT", tmp_path)
    monkeypatch.setattr(samples, "available_physical_mib", lambda: 2048)
    monkeypatch.setattr(samples, "available_commit_mib", lambda: 4096)
    samples.generate_preview(row, None, synth)
    assert not synth.engines
    assert record == ["synthesis", "released", "synthesis"]
    assert row["wav_sha256"] == hashlib.sha256(b"new").hexdigest()


def test_preview_low_memory_timeout_does_not_load_another_engine(monkeypatch):
    synth = SimpleNamespace(engines={"unused": object()}, refresh_voices=lambda: None)
    monkeypatch.setattr(samples, "available_physical_mib", lambda: 200)
    monkeypatch.setattr(samples, "available_commit_mib", lambda: 8192)
    with pytest.raises(samples.SpeechMemoryLow, match="--resume"):
        samples.recover(synth, seconds=0)
    assert not synth.engines
