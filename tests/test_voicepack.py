import hashlib
import errno
from pathlib import Path
import shutil
import numpy as np
import pytest
from dot import voicepack as vp
from dot import settings


def data(key="profile:quiet", **changes):
    return dict(dict(id=key, group="custom", zh="轻声", en="Quiet", f0=143, order=3), **changes)


def test_copy_rename_refresh_delete_and_no_resurrection(tmp_path, monkeypatch):
    home = tmp_path / "Shared home 中文"
    home.mkdir()
    monkeypatch.setattr(settings, "TTS_HOME", home)
    (home / "voma-v1.json").write_text("{}")
    path = vp.folder(home) / "轻声.voma"
    pack = vp.write(path, data(), vector=np.ones(256))
    assert pack.vector().shape == (1, 256, 1)
    assert settings.voices() == {"profile:quiet": "轻声"}
    assert settings.voices(True) == {"profile:quiet": "Quiet"}
    with pytest.raises(FileExistsError):
        vp.write(path, data(), vector=np.ones(256))
    copied = path.with_name("2.voma")
    shutil.copyfile(path, copied)
    vp.clear()
    assert len(vp.scan(home)[1]) == 1
    copied.unlink()
    name = path.rename(path.with_name("renamed.voma"))
    vp.clear()
    assert vp.get(home, pack.key).path == name
    name.unlink()
    settings.refresh_voices()
    assert settings.voices() == {}


@pytest.mark.parametrize("extra", [
    {"order":"xx"}, {"order":True}, {"f0":"123"}, {"f0":float("inf")}, {"group":"no"}, {"kind":"exe"},
    {"id":"profile:../../x"}, {"zh":"bad\nname"}, {"lang":22}, {"id":"kokoro:333"},
])
def test_reject_metadata(tmp_path, extra):
    doc = data(version=1, kind="profile")
    doc.update(extra)
    if extra.get("f0") == float("inf"):
        with pytest.raises(ValueError):
            vp._head(doc)
        return
    a = vp.folder(tmp_path)
    a.mkdir()
    (a / "bad.voma").write_bytes(vp._head(doc))
    assert not vp.scan(tmp_path)[0] and vp.scan(tmp_path)[1]


def test_bad_hash_or_incomplete_graph(tmp_path):
    src = tmp_path / "input.onnx"
    src.write_bytes(b"-" * 1000000)
    pack = vp.write(vp.folder(tmp_path)/"ok.voma", data("rvc:abc", sample_rate=40000), model=src)
    assert pack.verify().is_file()
    assert hashlib.sha256(pack.path.read_bytes()[pack.offset:]).digest() == hashlib.sha256(src.read_bytes()).digest()
    with pack.path.open("r+b") as stream:
        stream.seek(-1, 2)
        stream.write(b"0")
    vp.clear()
    with pytest.raises(ValueError, match="checksum"):
        vp.read(pack.path).verify()
    with pack.path.open("r+b") as stream:
        stream.truncate(400)
    vp.clear()
    assert not vp.scan(tmp_path)[0]


def test_install_check_reads_payloads_and_excludes_service_entries(tmp_path):
    from tools.verify_install import inspect_voices
    from dot.services import CATALOG
    folder = vp.folder(tmp_path)
    vp.write(folder/"profile.voma", data(), vector=np.ones(256))
    pack = vp.write(folder/"tone.voma", data("kokoro:3"), style=b"a"*vp.STYLE_BYTES)
    key = next(iter(CATALOG))
    vp.write(folder/"remote.voma", CATALOG[key].metadata(key, 7))
    result = inspect_voices(tmp_path)
    assert result["file_count"] == 3 and result["voice_count"] == 2
    assert result["kind_counts"] == {"profile": 1, "kokoro": 1, "service": 1}
    assert not result["errors"]
    with pack.path.open("r+b") as stream:
        stream.seek(-1, 2)
        stream.write(b"z")
    invalid = inspect_voices(tmp_path)
    assert invalid["voice_count"] == 1 and "checksum" in invalid["errors"][0]


def test_only_installed_kokoro_styles_go_to_native_engine(tmp_path):
    for key in (58, 3):
        vp.write(vp.folder(tmp_path) / f"{key}.voma", data("kokoro:" + str(key)),
                 vector=np.ones(256), style=bytes([key])*vp.STYLE_BYTES)
    with vp.speaker_bank(tmp_path, tmp_path/"missing") as (temp, mapping):
        assert mapping == {3:0, 58:1}
        assert temp.read_bytes() == bytes([3])*vp.STYLE_BYTES + bytes([58])*vp.STYLE_BYTES
        assert vp.speaker_index(mapping, 92) == 1 and vp.speaker_index(mapping, 0) == 0
    assert not temp.exists()
    with vp.speaker_bank(tmp_path,tmp_path/"missing",expected_rows=103) as (temp,mapping):
        assert temp.stat().st_size==vp.STYLE_BYTES*103
        assert mapping=={3:0,58:1}
        with temp.open("rb") as f:
            f.seek(vp.STYLE_BYTES*2)
            while data_block:=f.read(2**20):
                assert data_block.count(b"\0")==len(data_block)
    assert not temp.exists()
    assert not list(tmp_path.glob("*.part"))


def _full_bank(home):
    styles = [bytes([k+1])*vp.STYLE_BYTES for k in range(2)]
    for k,style in enumerate(styles):
        vp.write(vp.folder(home)/f"{k}.voma", data(f"kokoro:{k}"), style=style)
    original = home/"voices.bin"
    original.write_bytes(b"".join(styles))
    return original


def test_full_installation_needs_no_scratch_file(tmp_path,monkeypatch):
    original = _full_bank(tmp_path)
    def no_write(*args,**kwargs):
        pytest.fail("No file or space probe needed for identical voices")
    monkeypatch.setattr(vp.tempfile, "NamedTemporaryFile", no_write)
    monkeypatch.setattr(vp.shutil, "disk_usage", no_write)
    with vp.speaker_bank(tmp_path, original, expected_rows=2) as (bank, mapping):
        assert bank == original and mapping == {0:0,1:1}
    assert original.stat().st_size == 2*vp.STYLE_BYTES


@pytest.mark.parametrize("change", ["different","truncated","removed"])
def test_mismatched_bank_still_uses_only_installed_styles(tmp_path,change):
    original = _full_bank(tmp_path)
    expected = original.read_bytes()
    if change == "different":
        original.write_bytes(expected[::-1])
    elif change == "truncated":
        original.write_bytes(expected[:-1])
    else:
        (vp.folder(tmp_path)/"1.voma").unlink()
        expected = expected[:vp.STYLE_BYTES]+bytes(vp.STYLE_BYTES)
    with vp.speaker_bank(tmp_path, original, expected_rows=2) as (bank, mapping):
        assert bank != original and bank.read_bytes() == expected
        assert mapping == ({0:0} if change=="removed" else {0:0,1:1})
    assert not bank.exists() and original.exists()


def test_original_cannot_hide_a_corrupt_plugin(tmp_path):
    original = _full_bank(tmp_path)
    with (vp.folder(tmp_path)/"0.voma").open("r+b") as f:
        f.seek(-1,2)
        f.write(b"x")
    with pytest.raises(ValueError,match="checksum"):
        with vp.speaker_bank(tmp_path, original, expected_rows=2):
            pytest.fail("Corrupt voice accepted")


@pytest.mark.parametrize("phase", ["preflight","write"])
def test_no_space_cleans_partial_table_and_reports_drive(tmp_path,monkeypatch,phase):
    from dot import paths
    from types import SimpleNamespace
    original = _full_bank(tmp_path)
    original.unlink()
    monkeypatch.setattr(paths,"DATA",tmp_path/"local")
    if phase == "preflight":
        monkeypatch.setattr(vp.shutil,"disk_usage",lambda path:SimpleNamespace(free=0))
    else:
        create = vp.tempfile.NamedTemporaryFile
        def partial(*args,**kwargs):
            f = create(*args,**kwargs)
            def fail(buf):
                f.file.write(buf[:1])
                raise OSError(errno.ENOSPC, "disk full")
            f.write = fail
            return f
        monkeypatch.setattr(vp.tempfile,"NamedTemporaryFile",partial)
    with pytest.raises(RuntimeError, match="磁盘空间不足.*Low disk space"):
        with vp.speaker_bank(tmp_path, original, expected_rows=2):
            pytest.fail("Unexpected table")
    assert not list((paths.DATA/"runtime").iterdir())


def test_invalid_vectors_do_not_create_files(tmp_path):
    for vector in (np.zeros(256), np.full(256, np.nan), np.ones(255)):
        with pytest.raises(ValueError):
            vp.write(tmp_path / "test.voma", data(), vector=vector)
    assert not list(tmp_path.iterdir())
