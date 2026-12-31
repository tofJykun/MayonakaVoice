from pathlib import Path
import json

import numpy as np
import pytest
from dot import settings, voicepack as vp
from tools.accept_voice import accept


def make(path, key, value):
    return vp.write(path, dict(id=key, group="custom", zh="轻声", en="Quiet", f0=155),
                    vector=np.full(256, value))


@pytest.mark.parametrize("new", ["profile:other", "profile:test"])
def test_explicit_replacement_and_reversible_copy(tmp_path, new):
    home = tmp_path / "home"
    backup = tmp_path / "rollback"
    before = make(vp.folder(home)/"prior.voma", "profile:test", 1)
    after = make(tmp_path/"incoming.voma", new, 2)
    old = vp.checksum(before.path)
    kw = dict(key=new, digest=vp.checksum(after.path), replace=before.key, home=home, backups=backup)
    assert not accept(after.path, **kw)["applied"] and not backup.exists()
    with pytest.raises(ValueError):
        accept(after.path, **dict(kw, digest="0"*64), apply=True)
    assert vp.checksum(before.path) == old
    result = accept(after.path, **kw, apply=True)
    assert result["applied"] and result["old_sha256"] == old
    assert set(vp.scan(home)[0]) == {new}
    assert vp.checksum(vp.get(home, new).path) == kw["digest"]
    assert vp.checksum(backup/(old+".voma")) == old
    assert not list(tmp_path.rglob("*.part"))


def test_existing_different_id_conflict_leaves_both_untouched(tmp_path):
    home = tmp_path / "home"
    before = make(vp.folder(home)/"prior.voma", "profile:test", 1)
    other = make(vp.folder(home)/"else.voma", "profile:other", 2)
    after = make(tmp_path/"incoming.voma", other.key, 3)
    with pytest.raises(ValueError, match="conflict"):
        accept(after.path, key=other.key, digest=vp.checksum(after.path), replace=before.key,
               home=home, backups=tmp_path/"rollback", apply=True)
    assert before.verify().exists() and other.verify().exists()


def test_add_has_no_overwrite_and_checks_actual_digest(tmp_path):
    home = tmp_path / "home"
    prior = make(vp.folder(home)/"prior.voma", "profile:first", 1)
    new = make(tmp_path/"incoming.voma", "profile:second", 2)
    opts = dict(home=home,replace=None,key=new.key,digest=vp.checksum(new.path))
    with pytest.raises(ValueError,match="digest"):
        accept(new.path,**dict(opts,digest="0"*64),apply=True)
    assert not accept(new.path,**opts)["applied"]
    assert set(vp.scan(home)[0]) == {prior.key}
    assert accept(new.path,**opts,apply=True)["applied"]
    assert set(vp.scan(home)[0]) == {prior.key,new.key}
    assert prior.verify().exists() and new.verify().exists()
    assert vp.checksum(vp.get(home,new.key).verify()) == opts["digest"]
    with pytest.raises(ValueError,match="conflicting"):
        accept(new.path,**opts,apply=True)
    assert not list(home.rglob("*.part"))


def test_add_never_replaces_a_different_id_using_the_same_filename(tmp_path):
    home = tmp_path / "home"
    prior = make(vp.folder(home)/"profile_second.voma", "profile:first", 1)
    new = make(tmp_path/"incoming.voma", "profile:second", 2)
    with pytest.raises(ValueError,match="conflicting"):
        accept(new.path,key=new.key,digest=vp.checksum(new.path),replace=None,home=home,apply=True)
    assert prior.verify().exists() and new.verify().exists()


def test_missing_old_selection_prefers_its_offline_successor(tmp_path, monkeypatch):
    config = tmp_path / "prefs.json"
    available = {"kokoro:3": "one"}
    monkeypatch.setattr(settings, "voices", lambda *a, **kw: available)
    config.write_text(json.dumps(dict(voice="profile:vs_ling")))
    assert settings.Settings.read(config).voice == "kokoro:3"
    available["gsv:yuezheng_ling"] = "two"
    assert settings.Settings.read(config).voice == "gsv:yuezheng_ling"
    available["profile:vs_ling"] = "three"
    assert settings.Settings.read(config).voice == "profile:vs_ling"
