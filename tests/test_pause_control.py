"""Manual silence timing, compatibility and UI. No external devices or requests."""
from concurrent.futures import Future
import json
from types import SimpleNamespace
import wave

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog

from main import make_app
from dot import audio, engines, fonts, theme
from dot.dialogs import SettingsDialog
from dot.settings import Settings
from tools.release import safe_name


@pytest.mark.parametrize("value", [0, 200, 201, 224, 288, 320, 480, 544, 672, 703, 1200, 1871, 2999, 3000])
def test_pause_roundtrip_is_lossless_in_both_modes(tmp_path, value):
    path = tmp_path / "settings.json"
    cfg = Settings(silence_ms=value, app_wait_seconds=15)
    cfg.save(path)
    saved = Settings.read(path)
    assert saved.silence_ms == value and saved.app_wait_seconds == 15
    for casual in (True, False):
        saved.casual = casual
        assert saved.endpoint_ms == (value or (288 if casual else 544))


@pytest.mark.parametrize("bad", [True, -3, 199, 3001, 20000, 1.2, "1200", None])
def test_invalid_pause_falls_back_to_auto_without_resetting_other_fields(tmp_path, bad):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(dict(silence_ms=bad, casual=True, app_wait_seconds=10)))
    saved = Settings.read(path)
    assert saved.silence_ms == 0 and saved.endpoint_ms == 288 and saved.app_wait_seconds == 10


@pytest.fixture
def make_dialog(monkeypatch, tmp_path):
    app = make_app()
    monkeypatch.setattr(fonts, "FOLDER", tmp_path)
    dialogs = []

    def make(cfg):
        theme.apply(app, cfg)
        d = SettingsDialog(None, cfg, lambda *_: None)
        dialogs.append(d)
        d.show()
        app.processEvents()
        return d
    yield make
    for d in dialogs:
        d.close()
        d.deleteLater()
    app.processEvents()


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_automatic_baseline_manual_drag_numeric_entry_and_cancel(make_dialog, lang):
    original = Settings(language=lang, app_wait_seconds=20)
    d = make_dialog(original)
    c = d.pause
    assert (c.slider.minimum(), c.slider.maximum()) == (200, 3000)
    assert c.auto.isChecked() and c.setting() == 0 and c.slider.value() == 544
    d.switches["casual"].click()
    assert c.slider.value() == 288 and c.seconds.value() == .288 and c.setting() == 0
    c.auto.click()
    assert c.setting() == 1200
    c.slider.setValue(1472)
    assert c.seconds.value() == 1.472
    c.auto.click()
    assert c.setting() == 0 and c.seconds.value() == .288
    c.auto.click()
    assert c.setting() == 1472
    c.auto.click()
    QTest.keyClick(c.slider, Qt.Key_End)
    assert not c.auto.isChecked() and c.setting() == 3000 and c.seconds.value() == 3.
    QTest.keyClick(c.slider, Qt.Key_Home)
    assert c.setting() == 200 and c.seconds.value() == .2
    QTest.keyClick(c.slider, Qt.Key_Right)
    assert c.setting() == 210
    c.auto.click()
    c.seconds.setFocus()
    c.seconds.selectAll()
    QTest.keyClicks(c.seconds, "0.288")
    assert c.setting() == 288 and not c.auto.isChecked()
    c.auto.click()
    c.seconds.selectAll()
    QTest.keyClicks(c.seconds, "1.25")
    d.read_audio()
    assert not c.auto.isChecked() and c.slider.value() == 1250
    assert d.cfg.silence_ms == 1250 and d.cfg.app_wait_seconds == 20
    d.reject()
    assert original.silence_ms == 0 and not original.casual


@pytest.mark.parametrize("ms", [0, 224, 288, 544, 672, 1200, 3000])
def test_accept_reopen_and_mode_switch_keep_the_saved_value(make_dialog, ms, tmp_path):
    d = make_dialog(Settings(silence_ms=ms))
    d.switches["casual"].click()
    assert d.pause.slider.value() == (ms or 288)
    d.save_button.click()
    assert d.result() == QDialog.Accepted and d.cfg.silence_ms == ms
    path = tmp_path / "prefs.json"
    d.cfg.save(path)
    reopened = make_dialog(Settings.read(path))
    assert reopened.pause.setting() == ms
    assert reopened.pause.auto.isChecked() == (ms == 0)
    reopened.pause.auto.setChecked(True)
    reopened.save_settings()
    assert reopened.cfg.silence_ms == 0


def prediction(_):
    f = Future()
    f.set_result(SimpleNamespace(text="你准备好了吗？", language="zh", corroborated=True))
    return f


@pytest.fixture(scope="module")
def sentence():
    path = engines.SENSE / "test_wavs" / "ko.wav"
    if not path.is_file():
        pytest.skip("Requires the installed ASR test clips")
    with wave.open(str(path)) as clip:
        assert clip.getframerate() == 16000
        x = np.frombuffer(clip.readframes(clip.getnframes()), "<i2").astype("f") / 32768
    signal = np.flatnonzero(np.abs(x) > .02 * np.max(np.abs(x)))
    return x[signal[0]:signal[-1]+1]


def replay(samples, ms, auto=False):
    ep = audio.Endpoint(ms, on_candidate=prediction, automatic=auto)
    x = np.pad(samples, (4800, 64000))
    for pos in range(0, len(x), 160):
        result = ep.feed(x[pos:pos+160])
        if result is not None:
            return result[0], (pos + 160 - 4800 - len(samples)) / 16
    pytest.fail("No speech endpoint")


@pytest.mark.parametrize("ms", [200, 288, 544, 672, 978, 1245, 2450, 3000])
def test_recorded_speech_respects_manual_time_even_on_confirmed_requests(sentence, ms):
    captured, delay = replay(sentence, ms)
    assert len(captured) >= len(sentence)
    # 32 ms inference frames on a 10 ms block clock, plus model hangover.
    assert ms - 32 <= delay <= ms + 96
    if ms in (288, 544):
        assert replay(sentence, ms, True)[1] < delay


@pytest.mark.parametrize("gap,short,long", [(900, 672, 1200), (2450, 1200, 3000)])
def test_two_phrases_with_a_breath_become_one_utterance(sentence, gap, short, long):
    both = np.concatenate((sentence, np.zeros(gap*16, "f"), sentence))
    first, _ = replay(both, short)
    merged, delay = replay(both, long)
    assert len(first) < len(sentence) + gap*16 < len(both) <= len(merged)
    assert first.tobytes() in merged.tobytes()
    assert long - 32 <= delay <= long + 96


@pytest.mark.parametrize("suffix", ["ttf", "otf", "TTC", "OTC", "woff", "woff2", "fon", "eot"])
def test_release_rejects_fonts_outside_the_personal_folder_too(suffix):
    with pytest.raises(ValueError):
        safe_name("AppRuntime/assets/example." + suffix)
