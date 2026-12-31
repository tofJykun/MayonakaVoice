"""Regression for a short custom lexicon turning off Chinese word readings."""
from pathlib import Path
from dot import engines


def test_kokoro_loads_name_first_and_longest_lexicon_last(monkeypatch, tmp_path):
    import types
    built = []

    def config():
        obj = types.SimpleNamespace(model=types.SimpleNamespace(), validate=lambda: True)
        built.append(obj)
        return obj

    monkeypatch.setattr(engines.so, "OfflineTtsConfig", config)
    monkeypatch.setattr(engines.so, "OfflineTtsKokoroModelConfig", lambda **kw: types.SimpleNamespace(**kw))
    monkeypatch.setattr(engines.so, "OfflineTts", lambda cfg: cfg)
    monkeypatch.setattr(engines, "KOKORO", tmp_path)
    monkeypatch.setattr(engines, "required", str)
    monkeypatch.setattr(engines, "fst_path", str)
    result = engines.build_tts("kokoro", threads=2, gpu=False)
    assert built == [result]
    files = [Path(p).name for p in result.model.kokoro.lexicon.split(",")]
    assert files == ["mayonaka.lexicon", "lexicon-zh.txt", "lexicon-us-en.txt"]


def test_supplement_keeps_normal_readings_and_uses_only_first_variant():
    from tools.english_lexicon import supplement
    raw = ("minutes M IH1 N AH0 T S\nminutes(2) M AY0 N UW1 T S\n"
           "errors EH1 R ER0 Z # note\nminute M IH1 N IH0 T\n"
           "directories D AY0 R EH1 K T ER0 IY0 Z\n"
           "unlisted AH0 N L IH1 S T IH0 D\n\n")
    additions = supplement(raw, {"minute", "directory", "error"}, set())
    assert additions["minutes"] == "mˈɪnəts"
    assert additions["errors"] == "ˈɛɹəɹz"
    assert additions["directories"] == "dIɹˈɛktəɹiz"
    assert set(additions).isdisjoint({"minute", "minutes(2)", "unlisted"})


def test_checked_in_supplement_has_numbers_units_and_software_terms():
    import hashlib
    from tools.english_lexicon import LICENSE_SHA
    root = Path(__file__).resolve().parents[1] / "assets"
    rows = [s.split() for s in (root / "mayonaka.lexicon").read_text("utf8").splitlines()]
    by_name = {word: phones for word, *phones in rows}
    assert len(by_name) == len(rows)
    import re
    assert all(re.fullmatch("[a-z]+(?:'(?:s|re|m|d|ve|ll|t))?",word) and phones for word, phones in by_name.items())
    words = {"minutes", "questions", "errors", "directories", "reports", "shortcuts",
             "devices", "laptops", "passwords", "reminders", "notifications", "downloads",
             "plugin", "plugins", "timestamps", "config", "mayonaka", "mayonakavoice", "xiaoye",
             "readme", "what's", "where's", "that's", "would've", "quickstart", "pyinstaller", "wav", "yaml"}
    assert words <= by_name.keys()
    assert by_name["mina"] == ["m","ˈ","i","n","ə"]
    assert hashlib.sha256((root / "CMUdict-LICENSE.txt").read_bytes()).hexdigest() == LICENSE_SHA


def test_apostrophes_and_unlisted_initialisms_keep_known_words(tmp_path):
    from dot.speech_text import audible_english
    main = tmp_path / "us.txt"
    supplement = tmp_path / "extra.txt"
    main.write_bytes(b"open x\nfile z\nprofile a\nthese b\nquarter q\n")
    supplement.write_bytes(b"what's w\nwould've v\nreadme r\n")
    for source, expected in (
        ("What’s README?", "What's README?"),
        ("Open QVZX.", "Open Q V Z X."),
        ("I wouldʼve.", "I would've."),
        ("TheseFile 和 OpenFile", "These File 和 Open File"),
        ("Profile Open", "Profile Open"),
        ("quarterly", "Q U A R T E R L Y"),
        ("file 序号 23", "file 序号 23"),
        ("打开ABCD的说明。", "打开A B C D的说明。"),
    ):
        assert audible_english(source,main,supplement) == expected
    assert audible_english("Open QVZX.",tmp_path/"missing",supplement) == "Open QVZX."


def test_supplement_adds_trusted_contractions_and_preserves_supplied_pronunciation():
    from tools.english_lexicon import supplement
    data = ("what's W AH1 T S\nwhat's(2) W AH0 T S\nwhat W AH1 T\n"
            "i'm AY1 M\nwho'll HH UW1 L\nmay'be M EY1 B IY0\n")
    table = supplement(data, {"who","what","i'm","i","may"}, set())
    assert table["what's"] == "wˈʌts"
    assert table["who'll"] == "hˈul"
    assert not ({"what's(2)","what","i'm","may'be"} & set(table))
