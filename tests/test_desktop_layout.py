"""Folder-based launch, disk-space checks and safe archive replacement."""
from pathlib import Path
import json
from types import SimpleNamespace
import pytest
from tools import check_portable, deploy_desktop, release


def runtime(tmp_path):
    exe=tmp_path/"MayonakaVoice.exe"
    exe.write_bytes(b"test executable")
    for name in ("python311.dll","base_library.zip","PySide6/MSVCP140.dll","PySide6/Qt6Widgets.dll",
                 "native/MayonakaAudio.dll","native/MayonakaSpeech.dll","assets/asr-compact.conf",
                 "assets/mayonaka.lexicon"):
        file=tmp_path/"AppRuntime"/name
        file.parent.mkdir(parents=True,exist_ok=True)
        file.write_bytes(name.encode())
    members=deploy_desktop.inventory(tmp_path)
    receipt=tmp_path/"receipt.json"
    receipt.write_text(json.dumps(dict(exe_sha256=deploy_desktop.digest(exe),files=members)),encoding="utf8")
    return receipt


@pytest.mark.parametrize("change",["remove","empty","extra","exe"])
def test_runtime_inventory_detects_drift(tmp_path,change):
    receipt=runtime(tmp_path)
    assert len(deploy_desktop.verified_members(tmp_path,receipt))==8
    dll=tmp_path/"AppRuntime/PySide6/MSVCP140.dll"
    if change=="remove":
        dll.unlink()
    elif change=="empty":
        dll.write_bytes(b"")
    elif change=="extra":
        dll.with_name("unexpected.dll").write_bytes(b"untracked")
    else:
        (tmp_path/"MayonakaVoice.exe").write_bytes(b"another build")
    with pytest.raises(ValueError):
        deploy_desktop.verified_members(tmp_path,receipt)


def test_decline_before_creating_test_installation(tmp_path,monkeypatch):
    monkeypatch.setattr(check_portable.shutil,"disk_usage",lambda path:SimpleNamespace(free=550*2**20))
    check_portable.check_test_space(tmp_path)
    with pytest.raises(OSError):
        check_portable.check_test_space(tmp_path,45*2**20)


@pytest.mark.parametrize("mode",["no-room","failed-write","unrelated-part"])
def test_keep_last_good_archive(tmp_path,monkeypatch,mode):
    target=tmp_path/"MayonakaVoice-Windows-x64.zip"
    current=b"original"
    target.write_bytes(current)
    monkeypatch.setattr(release,"OUTPUT",tmp_path)
    monkeypatch.setattr(release,"DIST",target)
    partial=target.with_suffix(".zip.part")
    if mode=="unrelated-part":
        partial.write_bytes(b"prior job")
    def write(details,path):
        assert mode=="failed-write"
        path.write_bytes(b"incomplete")
        raise OSError("no space")
    monkeypatch.setattr(release,"write_verified_zip",write)
    monkeypatch.setattr(release.shutil,"disk_usage",lambda path:SimpleNamespace(free=0 if mode=="no-room" else 2**31))
    with pytest.raises((ValueError,OSError)):
        release.zip_release({"stub":{"bytes":128}})
    assert target.read_bytes()==current
    assert (partial.read_bytes()==b"prior job" if mode=="unrelated-part" else not partial.exists())
