from pathlib import Path
from dot import library as lib
from dot.speech_text import speech_plan, reading_language
from dot.settings import Settings, TTS_HOME


def test_cross_language_selection_is_separate_from_native_reader():
    for text, lang, source in [("こんにちは。元気ですか？", "ja", "plus:0"),
                               ("안녕하세요.", "ko", "laura:0"), ("我哋今晚見。", "yue", "yue:0"),
                               ("How can I help?", "en", "kokoro:3"), ("今天好吗？", "zh", "kokoro:3"),
                               ("Bonjour, merci.", "fr", "piper:siwis")]:
        for part, voice, code in speech_plan(text, "rvc:miku", cross=True):
            assert (voice, code) == ("rvc:miku", lang)
            assert lib.recipe(TTS_HOME, voice, code) == (source, ("rvc", "miku"))
    assert lib.recipe(TTS_HOME, "sovits:milky_green", "ja") == ("plus:0", ("sovits", "milky_green"))
    assert lib.recipe(TTS_HOME, "openvoice:kobe", "ko") == ("laura:0", ("openvoice", "kobe"))


def test_native_multilingual_models_do_not_need_approximation_mode():
    for lang in ("zh", "en", "ja", "ko"):
        text=lib.CUES[lang]
        plan=speech_plan(text, "bvp:kobe", cross=False, preferred=lang)
        assert plan and all(k=="bvp:kobe" and code==lang for _,k,code in plan)
    assert speech_plan("Hello.", "gsv:local", cross=False)[0][1]=="kokoro:0"
    assert speech_plan("Hello.", "gsv:local", cross=True)[0][1]=="gsv:local"


def test_language_is_stable_and_can_be_overridden():
    assert reading_language("English in a terminal") == "en"
    assert reading_language("in it is") == "en"
    assert reading_language("こんにちは") == "ja"
    assert reading_language("안녕") == "ko"
    assert reading_language("Guten Morgen") == "de"
    assert reading_language("北京", preferred="ja") == "ja"
    assert reading_language("Olá, tudo bem?") == "pt"
    assert reading_language("오늘", preferred="invalid") == "ko"
    assert speech_plan("Hallo", "piper:thorsten", preferred="de") == [("Hallo", "piper:thorsten", "de")]


def test_names_and_paths_are_bounded(tmp_path):
    import pytest
    assert len(lib.PIPER) >= 20
    for key in ("fanchen:187", "fanchen:../0", "cast:../../../x", "piper:../../z"):
        with pytest.raises((KeyError, ValueError)):
            lib.voice_path(tmp_path, key)
    assert lib.recipe(tmp_path, "piper:amy", "zh") == ("kokoro:3", None)
    assert lib.recipe(tmp_path, "piper:amy", "en") == ("piper:amy", None)
    assert lib.recipe(tmp_path, "cast:eula", "zh") == ("cast:eula", None)
    profile = tmp_path / "openvoice/profiles.json"
    profile.parent.mkdir()
    profile.write_text('{"piper:amy":{"usable":true,"f0":210}}', encoding="utf-8")
    lib.profiles.cache_clear()
    assert lib.recipe(tmp_path, "piper:amy", "zh") == ("kokoro:3", ("openvoice", "piper_amy"))


def test_preferences_language_roundtrip(tmp_path):
    path = tmp_path / "dot.json"
    Settings(reading_language="ko", cross_language=False).save(path)
    cfg = Settings.read(path)
    assert cfg.reading_language == "ko" and not cfg.cross_language
    Settings(reading_language="../no").save(path)
    assert Settings.read(path).reading_language == "auto"
