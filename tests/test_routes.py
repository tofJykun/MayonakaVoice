import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QDialog
from main import make_app
from dot import audio, process_audio as apps
from dot.dialogs import SettingsDialog, AppAudioDialog
from dot.settings import Settings
from dot.window import Window

TARGET = apps.Target(754, 13300000000000, "chrome.exe")


def dev(name):
    return audio.Device("Windows WASAPI|" + name, name, 5, 48000, 2, False)


TX = dev("CABLE Input (VB-Audio Virtual Cable)")
RX = dev("CABLE Output (VB-Audio Virtual Cable)")
WIDE = dev("CABLE In 16ch (VB-Audio Virtual Cable)")


@pytest.mark.parametrize("key", ["app|0|1|abc", "bad|12|34|a", "app|1|4|a/b", "app|x",
                                  "app|9999999999|4|player.exe", "app|1|4|a|b", "app|2|0|abc"])
def test_invalid_target(key):
    with pytest.raises(RuntimeError):
        apps.Target.parse(key)


def test_stale_process_cannot_attach(monkeypatch):
    assert apps.Target.parse(TARGET.key) == TARGET
    monkeypatch.setattr(apps, "supported", lambda: True)
    monkeypatch.setattr(apps, "identity", lambda _: apps.Target(TARGET.pid, TARGET.born+1, TARGET.exe))
    monkeypatch.setattr(apps, "_load", lambda: pytest.fail("Should not load capture DLL"))
    stream = apps.ProcessStream(audio.Device(TARGET.key, "Chrome", -1, 48000, 2, False), None)
    with pytest.raises(RuntimeError, match="restarted"):
        stream.start()
    stream.close()
    assert not stream.active


def test_tests_are_device_free_and_never_fall_back(monkeypatch):
    with pytest.raises(RuntimeError, match="disabled"):
        audio.open_input(TARGET.key, lambda *_: None)
    assert audio.virtual_cable([RX], [WIDE, TX]) == (TX, RX)
    assert audio.virtual_cable([], [WIDE]) == (None, None)
    assert audio.virtual_cable([RX], [TX, TX]) == (None, RX)
    monkeypatch.setattr(audio, "devices", lambda _: [TX, TX])
    with pytest.raises(RuntimeError):
        list(audio._output_candidates(TX.key))
    with pytest.raises(RuntimeError):
        list(audio._output_candidates(RX.key))


def test_app_review_is_independent():
    cfg = Settings()
    assert cfg.mic == cfg.output == "" and not cfg.review_input
    cfg.mic = TARGET.key
    assert cfg.review_input
    cfg.review_app = False
    assert not cfg.review_input
    cfg.review = True
    assert cfg.review_input


@pytest.mark.parametrize("language", ["zh", "en"])
def test_audio_routes_and_persistence(monkeypatch, tmp_path, language):
    app = make_app()
    monkeypatch.setattr(apps, "applications", lambda: [TARGET])
    monkeypatch.setattr(audio, "devices", lambda k: [RX] if k=="input" else [WIDE, TX])
    win = Window(Settings(language=language), autostart=False, writable=False, silent_test=True)
    dlg = SettingsDialog(win, win.cfg, lambda cfg: None)
    from PySide6.QtWidgets import QLineEdit, QLabel, QPlainTextEdit
    prompts = [w.placeholderText() for typ in (QLineEdit, QPlainTextEdit)
               for w in dlg.findChildren(typ)] + [w.text() for w in dlg.findChildren(QLabel)]
    assert not any(name in s for name in ("牢大", "老大", "劳大", "科比", "Kobe", "栗棕", "樱与海") for s in prompts)
    from dot.colors import PRESETS
    if language=="zh":
        assert "小夜、晓夜" in dlg.wake_aliases.placeholderText()
    from dot.wake import name_choices, address
    for name in ("小夜", "晓夜", "Mayonaka"):
        assert address(name+"，请读这份报告。", name_choices("晓夜")).state == "send"
    assert (PRESETS["chestnut"].zh, PRESETS["chestnut"].en) == ("橡实", "Acorn")
    assert (PRESETS["lagoon"].zh, PRESETS["lagoon"].en) == ("樱梦", "Reverie")
    def choose(d):
        if d.kind == "input":
            assert not d.use.isEnabled()
            d.apps.choose(TARGET.key)
            assert d.check.isChecked()
        assert d.use.isEnabled()
        return QDialog.Accepted
    monkeypatch.setattr(AppAudioDialog, "exec", choose)
    dlg.route_app("input")
    dlg.route_app("output")
    dlg.read_audio()
    assert dlg.cfg.mic == TARGET.key and dlg.cfg.output == TX.key
    assert win.cfg.mic == win.cfg.output == ""
    dest = tmp_path / "settings.json"
    dlg.cfg.save(dest)
    cfg = Settings.read(dest)
    assert cfg.mic == TARGET.key and cfg.output == TX.key
    win.cfg = cfg
    win.loaded = win.connected = win.warm = True
    win.update_controls()
    assert TARGET.exe in win.tip.text()
    monkeypatch.setattr(audio, "devices", lambda _: [])
    offline = SettingsDialog(win, cfg, lambda cfg: None)
    offline.save_settings()
    assert (offline.cfg.mic, offline.cfg.output) == (TARGET.key, TX.key)
    missing = AppAudioDialog(offline, "output")
    assert not missing.use.isEnabled()
    dlg.close()
    win.close()
    app.processEvents()
