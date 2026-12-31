"""Application silence, automatic review, hands-free and device lifetime regressions."""
from __future__ import annotations

import json
import os
from types import SimpleNamespace
import threading
import time

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from dot import audio, process_audio as apps, runtime
from dot.controller import Controller
from dot.settings import Settings

TARGET = apps.Target(754, 13300000000000, "chrome.exe")


@pytest.mark.parametrize("stored,expected", [(None, 0), (False, 0), (1, 0), ("30", 0), (-5, 0),
                                               (0, 0), (5, 5), (45, 45), (300, 300), (305, 0)])
def test_persistent_silence_range(tmp_path, stored, expected):
    path = tmp_path / "settings.json"
    assert Settings.read(path).app_wait_seconds == 0
    path.write_text(json.dumps({"app_wait_seconds": stored}), encoding="utf-8")
    assert Settings.read(path).app_wait_seconds == expected


def test_timer_excludes_processing_and_pauses_and_restarts_after_sound():
    timer = audio.AppWait(5, 0.)
    timer.check(4.99)
    timer.check(5.1, audible=True)
    timer.check(10.)
    timer.check(10.2, speech=True)
    timer.check(99., waiting=False)
    timer.check(103.99)
    with pytest.raises(audio.AppSilenceTimeout):
        timer.check(104.)
    no_limit = audio.AppWait(0, 0.)
    for seconds in (2, 5, 30, 180, 300, 3600, 86400):
        no_limit.check(seconds)


class SilentPipe:
    active = True
    latency = .01
    error = ""

    def abort(self, **kw):
        self.active = False

    def close(self, **kw):
        self.closed = True


@pytest.fixture
def silent(monkeypatch):
    state = SimpleNamespace(pipe=SilentPipe(), now=0., level=[], keep_going=True)
    device = audio.Device(TARGET.key, "chrome.exe", -1, 48000, 2, False)
    def start(key, callback):
        state.callback = callback
        return device, state.pipe
    monkeypatch.setattr(audio, "open_input", start)
    monkeypatch.setattr(audio, "monotonic", lambda: state.now)
    monkeypatch.setattr(audio, "Endpoint", lambda *a, **k: SimpleNamespace(
        speech=False, pending=None, feed=lambda x: None, finish=lambda: None))
    return state


def test_no_packets_for_minutes_is_not_a_stopped_microphone(silent, monkeypatch):
    mic = audio.Microphone(TARGET.key)
    def advance(*a, **kw):
        silent.now += 60
        if silent.now > 360:
            mic.cancelled.set()
        raise audio.queue.Empty
    monkeypatch.setattr(audio.queue.Queue, "get", advance)
    assert mic.capture() is None
    assert silent.now > 300 and silent.pipe.closed


def test_quiet_app_timeout_releases_without_microphone_fallback(silent, monkeypatch):
    mic = audio.Microphone(TARGET.key)
    def advance(*a, **kw):
        silent.now += 1
        raise audio.queue.Empty
    monkeypatch.setattr(audio.queue.Queue, "get", advance)
    with pytest.raises(audio.AppSilenceTimeout):
        mic.capture(app_wait_seconds=5)
    assert silent.now == 5 and not silent.pipe.active and silent.pipe.closed


@pytest.mark.parametrize("key,reason", [(TARGET.key, "closed"), ("", "stopped responding")])
def test_closure_and_microphone_failure_are_not_silence(silent, monkeypatch, key, reason):
    def interrupted(*a, **kw):
        silent.now = 8
        if key:
            silent.pipe.active = False
            silent.pipe.error = apps.CLOSED
        raise audio.queue.Empty
    monkeypatch.setattr(audio.queue.Queue, "get", interrupted)
    with pytest.raises(RuntimeError, match=reason):
        audio.Microphone(key).capture()
    assert silent.pipe.closed


def test_hold_to_talk_uses_key_release_even_for_apps(silent, monkeypatch):
    mic = audio.Microphone(TARGET.key)
    def advance(*a, **kw):
        silent.now = 35
        mic.released.set()
        raise audio.queue.Empty
    monkeypatch.setattr(audio.queue.Queue, "get", advance)
    assert mic.capture(manual=True, app_wait_seconds=5) is None
    assert silent.now == 35 and silent.pipe.closed


def test_idle_app_skips_zero_blocks_and_resumes_for_first_sound(silent, monkeypatch):
    mic = audio.Microphone(TARGET.key)
    samples = []
    def feed(x):
        samples.extend(x)
    monkeypatch.setattr(audio, "Endpoint", lambda *a, **kw: SimpleNamespace(speech=False, pending=None, feed=feed))
    def advance(*a, **kw):
        silent.now += .1
        if silent.now > 21:
            mic.cancelled.set()
            raise audio.queue.Empty
        x = np.full((4800, 2), 0.1 if silent.now > 20 else 0., np.float32)
        return silent.now, 1, x
    monkeypatch.setattr(audio.queue.Queue, "get", advance)
    mic.capture()
    assert max(samples) > .05 and len(samples) < 16000 * 3 and silent.pipe.closed


def test_app_noise_then_valid_review_never_posts_a_turn(monkeypatch):
    events = []
    ctrl = Controller(Settings(mic=TARGET.key, app_wait_seconds=25),
                      lambda name, data: events.append((name, data)), silent_test=True)
    words = iter(["", "明天会放晴吗？"])
    ctrl.rec = SimpleNamespace(close=lambda: None, decode=lambda x: SimpleNamespace(text=next(words), language="zh"))
    def capture(self, **kw):
        assert kw["app_wait_seconds"] == 25
        first = audio.Capture(np.ones(4000, "f"), 50., .01)
        assert not kw["on_utterance"](first)
        second = audio.Capture(np.ones(16000, "f"), 71., .01)
        assert kw["on_utterance"](second)
        return second
    monkeypatch.setattr(audio.Microphone, "capture", capture)
    try:
        job = ctrl._new_job("listen")
        ctrl._capture(job)
        assert ("review", ("明天会放晴吗？", "zh")) in events
        assert not any(name == "user" for name, _ in events)
        assert events[-1][1][0] == "review" and job.mic is None and ctrl.job is None
    finally:
        ctrl.close()


@pytest.mark.parametrize("review", [True, False])
def test_silence_finishes_once_without_error_or_resubmission(monkeypatch, review):
    events = []
    finished = threading.Event()
    def callback(name, value):
        events.append((name, value))
        if name == "done":
            finished.set()
    ctrl = Controller(Settings(mic=TARGET.key, review_app=review, app_wait_seconds=5),
                      callback, silent_test=True)
    def quiet(self, **kw):
        assert kw["app_wait_seconds"] == 5
        raise audio.AppSilenceTimeout()
    monkeypatch.setattr(audio.Microphone, "capture", quiet)
    try:
        ctrl.converse()
        assert finished.wait(2)
        assert [x[0] for event, x in events if event == "done"] == ["app_timeout"]
        assert ctrl.job is None and ctrl._handsfree is None
        assert not any(n in ("user", "listen_fault", "audio_error") for n, _ in events)
    finally:
        ctrl.close()


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_app_slider_and_wait_hint(monkeypatch, lang):
    from main import make_app
    from dot.dialogs import SettingsDialog, AppAudioDialog
    from dot.window import Window
    from PySide6.QtWidgets import QDialog
    app = make_app()
    monkeypatch.setattr(apps, "applications", lambda: [TARGET])
    win = Window(Settings(language=lang), autostart=False, writable=False, silent_test=True)
    dialog = SettingsDialog(win, win.cfg, lambda cfg: None)
    def choose(dlg):
        from PySide6.QtWidgets import QLabel
        dlg.show()
        dlg.resize(dlg.minimumWidth(), dlg.minimumHeight())
        app.processEvents()
        for note in dlg.findChildren(QLabel):
            if note.wordWrap() and note.isVisible():
                assert note.height() >= note.heightForWidth(note.width())
        assert dlg.use.height() >= dlg.use.sizeHint().height()
        dlg.apps.choose(TARGET.key)
        assert dlg.wait.minimum() == 0 and dlg.wait.maximum() == 60
        assert dlg.duration.text() == ("一直等待" if lang == "zh" else "No limit")
        dlg.wait.setValue(60)
        assert "300" in dlg.duration.text()
        dlg.wait.setValue(7)
        assert "35" in dlg.duration.text()
        return QDialog.Accepted
    monkeypatch.setattr(AppAudioDialog, "exec", choose)
    try:
        dialog.route_app("input")
        dialog.read_audio()
        assert dialog.cfg.app_wait_seconds == 35 and dialog.cfg.mic == TARGET.key
        assert win.cfg.app_wait_seconds == 0
        win.cfg = dialog.cfg
        win.phase = "listening"
        win.update_controls()
        assert "35" in win.tip.text()
        win._done("app_timeout", "listen", "")
        assert "一直等待" in win.last_notice or "No limit" in win.last_notice
        assert not win.continue_listening
    finally:
        dialog.close()
        win.close()
        app.processEvents()
