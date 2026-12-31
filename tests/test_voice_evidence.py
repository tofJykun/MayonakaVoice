from types import SimpleNamespace

import pytest

from dot.provenance import evidence, picker_name
from dot.controller import Controller
from dot.settings import Settings


@pytest.mark.parametrize("voice", ["profile:cinderella_cn", "profile:mine", "openvoice:sample",
                                   "gsv:cinderella_cn", "gsv:worldfood_cn"])
def test_no_unverified_profile_is_presented_as_verified(voice):
    assert evidence(voice) == "近似 / 待验证"
    assert picker_name(voice, "A" * 60, True).startswith("Approx. / unverified")
    assert picker_name(voice, "示例 · 对白近似") == "近似 / 待验证   ·   示例"
    assert evidence("rvc:foo") == evidence("sovits:foo") == "社区 / 待验证"
    assert evidence("niao:bar") == "拼接 / 待验证"
    for key in ("kokoro:3", "kokoro:92", "google:a", "volc:1", ""):
        assert not evidence(key)


def test_new_local_training_packs_use_header_without_a_fixed_name_or_an_installed_copy():
    meta = {"approx": True, "training_clips": 146}
    assert picker_name("gsv:custom", "新音色", metadata=meta) == "近似 / 待验证   ·   新音色"
    assert evidence("gsv:custom", True, metadata=meta) == "Approx. / unverified"
    for bad in (None, 0, False, True, "145", {}, -1):
        assert evidence("gsv:custom", metadata=dict(meta, training_clips=bad)) == "社区 / 待验证"
    assert evidence("gsv:custom", metadata={"approx": False, "training_clips": 3}) == "社区 / 待验证"


def test_muted_and_idle_evict_only_unused_models(monkeypatch):
    released = []
    c = Controller(Settings(), lambda *_: None)
    try:
        loaded = dict.fromkeys(["kokoro", "supertonic", "niao:geping", "melo"], True)
        c.synth = SimpleNamespace(engines=loaded, converter=None, refresh_voices=lambda: released.append(True))
        c.settings.voice = "niao:geping"
        c._last_language = "ja"
        monkeypatch.setattr("dot.runtime.available_commit_mib", lambda: 2300)
        c.job = object()
        c._idle_audio()
        assert len(loaded) == 4
        c.job = None
        c._idle_audio()
        assert set(loaded) == {"niao:geping", "supertonic"}
        c.settings.auto_speak = False
        c._idle_audio()
        assert not loaded and released == [True]
        assert c._current_voice == "" and not c._languages_primed
        assert c._base_engine("profile:a") == "kokoro"
    finally:
        c.synth = None
        c.close()
