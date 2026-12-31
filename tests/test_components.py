from pathlib import Path
import hashlib
import io
import tarfile
import threading
import zipfile

import pytest
from dot import components, dependencies


def description(data, kind="raw"):
    record = dict(bytes=len(data),sha256=hashlib.sha256(data).hexdigest(),
                  name="reader/index.bin", member="files/entry.bin")
    return dict(key="sample",category="languages",url="https://github.com/x",bytes=len(data),
                sha256=record["sha256"],extract=kind,files=[record])


@pytest.mark.parametrize("kind", ["raw","bz2","wheel"])
def test_staged_install_copy_hash_and_skip(tmp_path,kind,monkeypatch):
    known = b"abc"
    p=description(known,kind)
    data = io.BytesIO()
    if kind=="bz2":
        with tarfile.open(fileobj=data,mode="w:bz2") as z:
            for name in ("../../ignored.bin","files/entry.bin"):
                item=tarfile.TarInfo(name)
                item.size=len(known)
                z.addfile(item,io.BytesIO(known))
    elif kind=="wheel":
        with zipfile.ZipFile(data,"w") as z:
            z.writestr("../ignored.bin",b"data")
            z.writestr("files/entry.bin",known)
    else:
        data.write(known)
    package=data.getvalue()
    p.update(bytes=len(package),sha256=hashlib.sha256(package).hexdigest())
    cache=tmp_path/".mayonaka-download"
    cache.mkdir()
    (cache/(p["sha256"]+".part")).write_bytes(package)
    monkeypatch.setattr(components,"catalog",lambda:[p])
    assert components.missing(tmp_path)==[p]
    assert not components.missing(tmp_path,["gpu"])
    (tmp_path/"Voices").mkdir()
    voice=tmp_path/"Voices"/"user.voma"
    voice.write_bytes(b"keep")
    components.install(tmp_path,[p])
    assert not components.missing(tmp_path,hashes=True)
    file=tmp_path/"reader"/"index.bin"
    assert file.read_bytes()==known and voice.read_bytes()==b"keep"
    assert not (tmp_path.parent/"ignored.bin").exists()
    file.write_bytes(b"bad")
    assert not components.missing(tmp_path)
    assert components.missing(tmp_path,hashes=True)==[p]


@pytest.mark.parametrize("path",["../f","/path","E:/outside","a\\b","x:stream","./.."])
def test_do_not_leave_selected_folder(tmp_path,path):
    with pytest.raises(ValueError):
        components.within(tmp_path,path)


def test_wrong_member_leaves_installed_copy(tmp_path):
    p=description(b"abc")
    item=tmp_path/"reader"/"index.bin"
    item.parent.mkdir()
    item.write_bytes(b"old")
    downloaded=tmp_path/"input.bin"
    downloaded.write_bytes(b"bad")
    with pytest.raises(ValueError):
        components._unpack(tmp_path,downloaded,p,threading.Event(),tmp_path)
    assert item.read_bytes()==b"old"


def test_cancel_before_network(tmp_path):
    event=threading.Event()
    event.set()
    with pytest.raises(components.Cancelled):
        components.install(tmp_path,[description(b"x")],event)


def test_actual_pins_are_unique_and_have_no_selectable_voices():
    packages=components.catalog()
    assert len(packages)==23
    paths=[]
    for p in packages:
        assert len(p["sha256"])==64 and p["bytes"]>0
        for item in p["files"]:
            assert len(item["sha256"])==64 and not item["name"].endswith(".voma")
            assert not item["name"].startswith("Voices/")
            paths.append(item["name"])
    assert len(paths)==len(set(paths))


def test_integrity_scan_is_limited_to_core(tmp_path):
    import json
    manifest={"files":{"missing.dll":{"bytes":3,"sha256":"0"*64},
                       "Voices/user.voma":{"bytes":3,"sha256":"0"*64}}}
    (tmp_path/"portable.json").write_text(json.dumps(manifest),encoding="utf-8")
    assert dependencies.validate_release(tmp_path,hashes=True)==["missing.dll"]
