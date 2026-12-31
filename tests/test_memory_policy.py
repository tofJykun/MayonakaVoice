"""Desktop memory policy. No real driver, memory pressure or audio devices."""
import json
import os
import threading
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from dot import engines, runtime
from dot.controller import Controller
from dot.settings import Settings


@pytest.fixture(autouse=True)
def isolated_policy(monkeypatch):
    for name, value in (("_active", None), ("_adaptive_memory", True),
                        ("_reserve_gpu", False), ("_constrained", False)):
        monkeypatch.setattr(runtime, name, value)
    monkeypatch.setenv("MAYONAKA_SYSTEM_SCHEDULER", "1")
    monkeypatch.setattr(runtime, "private_mib", lambda: 160)
    monkeypatch.setattr(runtime, "available_commit_mib", lambda: 400)
    monkeypatch.setattr(runtime, "available_physical_mib", lambda: 100)


@pytest.mark.parametrize("legacy", [{}, {"adaptive_memory": "true"}, {"adaptive_memory": 1},
                                    {"adaptive_memory": None}])
def test_new_and_existing_profiles_start_unrestricted(tmp_path, legacy):
    path = tmp_path / "settings.json"
    assert not Settings().adaptive_memory and not Settings.read(path).adaptive_memory
    path.write_text(json.dumps({"reserve_gpu": True, **legacy}), encoding="utf-8")
    cfg = Settings.read(path)
    assert cfg.adaptive_memory is False and cfg.reserve_gpu is True
    for value in (True, False):
        cfg.adaptive_memory = value
        cfg.save(path)
        check = Settings.read(path)
        assert check.adaptive_memory is value and check.reserve_gpu is True


def test_no_memory_probe_or_artificial_floor_in_the_default_mode(monkeypatch):
    runtime.configure_speech()
    assert not runtime.adaptive_memory_enabled()
    for key in ("available_commit_mib", "available_physical_mib"):
        monkeypatch.setattr(runtime, key, lambda: pytest.fail("unexpected memory gate"))
    runtime.require_memory(999999)
    assert runtime.gpu_headroom() and runtime.can_preload()
    assert runtime.allows_memory(commit=999999, physical=999999)


def test_real_allocation_failure_remains_visible_without_automatic_limits():
    runtime.configure_speech()
    message = Controller._speech_error(MemoryError())
    assert "无法分配内存" in message and "could not allocate memory" in message
    assert Controller._speech_error(OSError("microphone unavailable")) == "microphone unavailable"


@pytest.mark.parametrize("adaptive,gaming,attempt,limited", [
    (False, False, True, False), (True, False, False, True),
    (False, True, False, False), (True, True, False, False)])
def test_low_memory_only_blocks_driver_when_requested(tmp_path, monkeypatch, adaptive, gaming, attempt, limited):
    lib = tmp_path / "sherpa_onnx/lib"
    lib.mkdir(parents=True)
    (lib / "onnxruntime_providers_cuda.dll").touch()
    attempts = []

    def driver(name):
        attempts.append(name)
        raise OSError("No test driver")

    monkeypatch.setattr(runtime, "GPU", tmp_path)
    monkeypatch.setattr(runtime.sys, "platform", "win32")
    monkeypatch.setattr(runtime.ctypes, "WinDLL", driver, raising=False)
    monkeypatch.delenv("DOT_CPU", raising=False)
    runtime.configure_speech(reserve_gpu=gaming, adaptive_memory=adaptive)
    assert runtime.setup() is False
    assert attempts == (["nvcuda.dll"] if attempt else [])
    assert runtime.memory_limited() is limited
    runtime.set_adaptive_memory(False)
    assert not runtime.memory_limited() and runtime.can_preload() is (not gaming)
    assert runtime.setup() is False  # Never remap an initialized process.
    assert len(attempts) == int(attempt)


@pytest.mark.parametrize("dual", [False, True])
def test_second_recognizer_starts_once_when_the_gate_is_removed(tmp_path, monkeypatch, dual):
    (tmp_path / "tokens.txt").touch()
    loads = []
    factory = SimpleNamespace(from_sense_voice=lambda **kw: object(),
                              from_transducer=lambda **kw: loads.append(kw) or object())
    monkeypatch.setattr(engines, "XASR", tmp_path)
    monkeypatch.setattr(engines, "SENSE", tmp_path)
    monkeypatch.setattr(engines, "so", SimpleNamespace(OfflineRecognizer=factory))
    monkeypatch.setattr(engines, "required", str)
    commits = iter((5000, 5000, 2100))
    monkeypatch.setattr(runtime, "available_commit_mib", lambda: next(commits))
    monkeypatch.setattr(runtime, "available_physical_mib", lambda: 900)
    rec = engines.Recognizer(threads=2, dual=dual)
    try:
        primary = rec.rec
        assert rec.mix is None and rec.mix_pending is dual
        runtime.set_adaptive_memory(False)
        assert rec.ensure_bilingual() is dual
        assert rec.rec is primary and bool(rec.mix) is dual
        assert not rec.ensure_bilingual() and not rec.mix_pending
        assert len(loads) == int(dual)
        if dual:
            assert loads[0]["num_threads"] == 2
    finally:
        rec.close()


@pytest.fixture
def speech(monkeypatch, tmp_path):
    events = []
    cfg = Settings(voice="kokoro:3", cross_language=False, continuous=False)
    ctrl = Controller(cfg, lambda name, data: events.append(name), silent_test=True)
    readers = {}
    ctrl.synth = SimpleNamespace(engines=readers, using_gpu=False, force_cpu=False, casual=False,
                                 converter=None, refresh_voices=lambda: None,
                                 speak=lambda text, key, *args, **kw: readers.setdefault(key.partition(":")[0], object()))
    ctrl.rec = SimpleNamespace(close=lambda: None)
    monkeypatch.setattr(engines, "SUPER", tmp_path)
    monkeypatch.setattr(engines, "YUE", tmp_path)
    try:
        yield ctrl, events, readers
    finally:
        ctrl.close()


def test_switch_off_resumes_postponed_start_and_switch_on_reclaims_readers(speech, monkeypatch):
    ctrl, events, readers = speech
    ctrl.rec = None
    factory = lambda: SimpleNamespace(warm=lambda: None, close=lambda: None)
    monkeypatch.setattr(engines, "Recognizer", factory)
    monkeypatch.setattr(engines, "detector", lambda ms: None)
    monkeypatch.setattr("dot.controller.word_costs", lambda: None)
    ctrl._warm(ctrl.settings)
    assert ctrl._deferred == "all" and events == ["audio_postponed"]
    ctrl._change_memory_policy(False)
    ctrl._idle_audio()
    assert not ctrl._deferred and events[-1] == "audio_ready_again"
    assert set(readers) == {"kokoro", "supertonic", "yue"}
    ctrl._idle_audio()
    assert len(readers) == 3
    ctrl._change_memory_policy(True)
    assert set(readers) == {"kokoro"}
    ctrl._warm(ctrl.settings)
    assert ctrl._preload_deferred and not ctrl._languages_primed
    assert set(readers) == {"kokoro"}
    monkeypatch.setattr(runtime, "available_commit_mib", lambda: 7000)
    monkeypatch.setattr(runtime, "available_physical_mib", lambda: 3400)
    ctrl._idle_audio()
    assert ctrl._languages_primed and not ctrl._preload_deferred
    assert set(readers) == {"kokoro", "supertonic", "yue"}


def test_idle_never_starts_background_loads_during_a_conversation(speech):
    ctrl, _, readers = speech
    ctrl._current_voice = ctrl.settings.voice
    ctrl._preload_deferred = True
    ctrl.rec.mix_pending = True
    calls = []
    ctrl.rec.ensure_bilingual = lambda: calls.append(True)
    runtime.set_adaptive_memory(False)
    ctrl.job = SimpleNamespace(conversation=SimpleNamespace(busy=False, cancel=threading.Event()))
    try:
        ctrl._idle_audio()
        assert not readers and not calls
    finally:
        ctrl.job = None
    ctrl._idle_audio()
    assert calls and set(readers) == {"supertonic", "yue"}


def test_no_repeated_retries_for_missing_languages_or_explicit_game_mode(speech, monkeypatch, tmp_path):
    ctrl, _, readers = speech
    runtime.configure_speech()
    monkeypatch.setattr(engines, "YUE", tmp_path / "missing")
    ctrl._warm(ctrl.settings)
    assert set(readers) == {"kokoro", "supertonic"} and not ctrl._preload_deferred
    monkeypatch.setattr(runtime, "_reserve_gpu", True)
    ctrl._idle_audio()
    assert set(readers) == {"kokoro"} and not ctrl._preload_deferred


def test_review_prioritizes_a_warm_reader_and_only_evicts_on_real_pressure(speech, monkeypatch):
    ctrl, events, readers = speech
    ctrl.settings.mic = "app|42|100|chrome.exe"
    ctrl.settings.voice = "bvp:test"
    # BVP is a self-contained converter, not an item in the external reader cache.
    ctrl.synth.speak = lambda *a, **k: setattr(ctrl.synth, "converter", SimpleNamespace(close=lambda: None))
    ctrl.synth.refresh_voices = lambda: setattr(ctrl.synth, "converter", None)
    monkeypatch.setattr(runtime, "available_commit_mib", lambda: 4200)
    monkeypatch.setattr(runtime, "available_physical_mib", lambda: 1500)
    ctrl._warm(ctrl.settings)
    assert not ctrl._app_readers_cold and ctrl.synth.converter and not ctrl._deferred and "warm" in events
    assert ctrl._current_voice == "bvp:test" and ctrl.settings.auto_speak
    monkeypatch.setattr(runtime, "available_commit_mib", lambda: 1600)
    before = ctrl.synth.converter
    for _ in range(3):
        ctrl._idle_audio()
        assert ctrl.synth.converter is before
    monkeypatch.setattr(runtime, "available_commit_mib", lambda: 750)
    ctrl._idle_audio()
    assert not readers and ctrl.synth.converter is None and ctrl._app_readers_cold
    monkeypatch.setattr(runtime, "available_commit_mib", lambda: 1600)
    ctrl._idle_audio()
    assert not readers and ctrl.synth.converter is None  # no unload/reload loop
    monkeypatch.setattr(runtime, "available_commit_mib", lambda: 6800)
    monkeypatch.setattr(runtime, "available_physical_mib", lambda: 2800)
    ctrl._idle_audio()
    assert not ctrl._app_readers_cold and not readers and ctrl.synth.converter is not None


def test_no_automatic_app_eviction_when_disabled_or_using_microphone(speech, monkeypatch):
    ctrl, _, readers = speech
    cfg = ctrl.settings
    readers["kokoro"] = object()
    assert not ctrl._trim_app_readers(cfg)
    cfg.mic = "app|42|100|chrome.exe"
    runtime.set_adaptive_memory(False)
    assert not ctrl._trim_app_readers(cfg) and readers
    runtime.set_adaptive_memory(True)
    assert ctrl._trim_app_readers(cfg) and not readers
    cfg.mic = ""
    runtime.set_adaptive_memory(False)
    ctrl._warm(cfg)
    assert not ctrl._app_readers_cold and "kokoro" in readers


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_dialog_cancel_and_save_are_serialized_with_warming(monkeypatch, lang):
    from dot.dialogs import SettingsDialog
    from dot.window import Window
    from main import make_app

    runtime.configure_speech()
    app = make_app()
    win = Window(Settings(language=lang), autostart=False, writable=False, silent_test=True)
    seen = []
    monkeypatch.setattr(win.ctrl, "_warm", lambda cfg: seen.append(
        (cfg.adaptive_memory, runtime.adaptive_memory_enabled())))
    win.ctrl._current_voice = win.cfg.voice
    win.loaded = win.warm = win.connected = True
    win._no_voices = False
    accept = False

    def choose(dialog):
        previous = win.cfg.adaptive_memory
        assert dialog.adaptive_memory.isChecked() is previous
        note = dialog.memory_hint.text()
        dialog.adaptive_memory.click()
        assert dialog.memory_hint.text() != note and not dialog.reserve_gpu.isChecked()
        assert "restart" in dialog.memory_hint.text().lower() or "重启" in dialog.memory_hint.text()
        dialog.read_audio()
        assert runtime.adaptive_memory_enabled() is previous and win.cfg.adaptive_memory is previous
        if accept:
            dialog.save_settings()
        else:
            dialog.reject()
        return dialog.result()

    monkeypatch.setattr(SettingsDialog, "exec", choose)
    try:
        for accept, expected in ((False, False), (True, True), (True, False)):
            win.configure()
            done = threading.Event()
            win.ctrl.audio.post(done.set)
            assert done.wait(3)
            assert win.cfg.adaptive_memory is expected
            assert runtime.adaptive_memory_enabled() is expected
        assert seen == [(True, True), (False, False)]
    finally:
        win.close()
        app.processEvents()


@pytest.mark.parametrize("kind", ["listen", "typed", "hold"])
@pytest.mark.parametrize("failure", [runtime.SpeechMemoryLow, MemoryError])
def test_pressure_fallback_stays_for_one_answer_then_recovers(speech,monkeypatch,kind,failure):
    from dot import system_voice
    import numpy as np
    ctrl, events, _ = speech
    monkeypatch.setattr(runtime,"available_commit_mib",lambda: 1180)
    monkeypatch.setattr(runtime,"available_physical_mib",lambda: 420)
    ctrl._deferred = "output"
    ctrl._app_readers_cold = True
    selected, fallback = [], []
    def local(job, text, voice, speed, lang):
        selected.append(voice)
        if len(selected) == 1:
            raise failure("Not enough memory")
        return "selected", 24000
    def windows(text,lang,speed,stop):
        fallback.append((text,lang,speed,stop))
        return np.full(2205,.2,np.float32), 22050
    monkeypatch.setattr(ctrl,"_render_local",local)
    monkeypatch.setattr(system_voice,"render",windows)
    job = ctrl._new_job(kind)
    assert job.settings.auto_speak
    for msg in ("第一个片段。","第二个片段。"):
        assert ctrl._render_reply(job,msg,ctrl.settings.voice,1,"zh")[1] == 22050
    assert job.system_speech and selected == ["kokoro:3"]
    assert len(fallback) == 2 and fallback[0][1:] == ("zh",1,job.stop)
    assert events.count("system_speech") == 1
    ctrl._complete(job, "ok")
    next_job = ctrl._new_job(kind)
    assert ctrl._render_reply(next_job,"已经恢复。",ctrl.settings.voice,1,"zh") == ("selected",24000)
    assert not next_job.system_speech and not ctrl._app_readers_cold and not ctrl._deferred
    assert events.count("audio_ready_again") == 1 and len(fallback) == 2
    ctrl._complete(next_job,"ok")


@pytest.mark.parametrize("kind,adaptive,room",
                         [("preview",True,1600), ("replay",True,1600),
                          ("typed",False,1600), ("listen",True,305)])
def test_fallback_does_not_replace_a_preview_or_bypass_opt_out(speech,monkeypatch,kind,adaptive,room):
    from dot import system_voice
    ctrl, events, _ = speech
    def local(*args):
        raise runtime.SpeechMemoryLow("Pressure")
    runtime.set_adaptive_memory(adaptive)
    monkeypatch.setattr(runtime,"available_commit_mib",lambda: room)
    monkeypatch.setattr(runtime,"available_physical_mib",lambda: 600)
    monkeypatch.setattr(ctrl,"_render_local",local)
    monkeypatch.setattr(system_voice,"render",lambda *a: pytest.fail("Unexpected fallback"))
    job = ctrl._new_job(kind)
    with pytest.raises(runtime.SpeechMemoryLow,match="Pressure"):
        ctrl._render_reply(job,"保持设置",ctrl.settings.voice,1,"zh")
    assert not job.system_speech and "system_speech" not in events
    ctrl._complete(job,"ok")


def test_missing_windows_pack_preserves_text_and_honors_cancel(speech,monkeypatch):
    from dot import system_voice
    ctrl, events, _ = speech
    def local(*args):
        raise runtime.SpeechMemoryLow("Pressure")
    def windows(*args):
        raise system_voice.Unavailable("Missing pack")
    monkeypatch.setattr(runtime,"available_commit_mib",lambda: 1300)
    monkeypatch.setattr(runtime,"available_physical_mib",lambda: 600)
    monkeypatch.setattr(ctrl,"_render_local",local)
    monkeypatch.setattr(system_voice,"render",windows)
    job = ctrl._new_job("typed")
    with pytest.raises(runtime.SpeechMemoryLow,match="Pressure"):
        ctrl._render_reply(job,"확인",ctrl.settings.voice,1,"ko")
    assert not job.system_speech and not job.error and "system_speech" not in events
    job.system_speech = True
    job.stop.set()
    with pytest.raises(InterruptedError):
        ctrl._render_reply(job,"확인",ctrl.settings.voice,1,"ko")
    ctrl._complete(job,"cancel")


@pytest.mark.parametrize("available,expected", [(330,False), (970,True)])
def test_typed_reply_can_use_windows_while_asr_is_cold(speech, monkeypatch, available, expected):
    from dot import system_voice
    import numpy as np
    ctrl, events, _ = speech
    ctrl.rec = ctrl.synth = ctrl.player = None
    ctrl._deferred = "all"
    monkeypatch.setattr(runtime, "available_commit_mib", lambda: available)
    monkeypatch.setattr(runtime, "available_physical_mib", lambda: 400)
    def windows(text,lang,speed,stop):
        assert expected and lang == "zh"
        return np.full(2205,.2,np.float32), 22050
    monkeypatch.setattr(system_voice,"render",windows)
    job = ctrl._new_job("typed")
    job.language = "zh"
    ctrl._play(job,"可以继续。")
    assert ("system_speech" in events) is expected and ("playback_skipped" in events) is not expected
    assert job.settings.auto_speak and not job.error and ctrl._deferred == "all" and ctrl.rec is None
    assert ctrl.player is None or ctrl.player.stream is None
    ctrl._complete(job, "ok")


def test_temporary_asr_allocation_failure_keeps_the_primary_reader(monkeypatch, tmp_path):
    (tmp_path / "tokens.txt").touch()
    monkeypatch.setattr(engines, "SENSE", tmp_path)
    monkeypatch.setattr(engines, "XASR", tmp_path)
    monkeypatch.setattr(engines, "required", str)
    monkeypatch.setattr(runtime, "available_commit_mib", lambda: 4900)
    monkeypatch.setattr(runtime, "available_physical_mib", lambda: 1800)
    def transducer(**kw):
        raise RuntimeError("std::bad_alloc")
    fake = SimpleNamespace(from_sense_voice=lambda **kw: object(), from_transducer=transducer)
    monkeypatch.setattr(engines,"so",SimpleNamespace(OfflineRecognizer=fake))
    rec = engines.Recognizer()
    try:
        primary = rec.rec
        assert rec.mix is None and rec.mix_pending
        fake.from_transducer = lambda **kw: object()
        assert rec.ensure_bilingual() and rec.rec is primary and rec.mix and not rec.mix_pending
    finally:
        rec.close()


def test_fallback_does_not_hide_unrelated_engine_errors(speech,monkeypatch):
    from dot import system_voice
    ctrl, _, _ = speech
    def broken(*args):
        raise RuntimeError("Invalid voice dictionary")
    monkeypatch.setattr(ctrl,"_render_local",broken)
    monkeypatch.setattr(system_voice,"render", lambda *a: pytest.fail("Unexpected fallback"))
    job = ctrl._new_job("typed")
    with pytest.raises(RuntimeError, match="Invalid voice dictionary"):
        ctrl._render_reply(job,"普通文字",ctrl.settings.voice,1,"zh")
    ctrl._complete(job,"error")


@pytest.mark.parametrize("done,cold,expected", [(False, True, 1), (True, True, 0), (False, False, 0)])
def test_prepare_evicted_voice_during_codex_wait_only(speech, monkeypatch, done, cold, expected):
    from dot.audio import Player
    ctrl, _, _ = speech
    ctrl._app_readers_cold = cold
    ctrl.player = Player("", silent_test=True)
    job = ctrl._new_job("typed")
    job.language = "zh"
    if done:
        job.final_ready.set()
    attempts = []
    ctrl.synth.prepare_reader = lambda *args: attempts.append(args)
    ctrl.synth.speak = lambda *a, **kw: pytest.fail("No warm-up synthesis on an active turn")
    ctrl._prime_player(job)
    assert attempts == [("kokoro:3","zh")] * expected and ctrl.player.stream is None
    ctrl._complete(job,"ok")


@pytest.mark.parametrize("key,lang", [("bvp:kobe","zh"), ("gsv:demo","zh"), ("kokoro:3","en")])
def test_preparation_resolves_the_real_native_reader_only(key, lang, monkeypatch):
    synth = engines.Synthesizer()
    calls = []
    monkeypatch.setattr(synth, "_standalone_voice", calls.append)
    monkeypatch.setattr(synth, "engine", calls.append)
    synth.prepare_reader(key, lang)
    assert calls == ["kokoro" if key.startswith("kokoro:") else key]
    for skip in ("google:one", "volc:two", "rvc:three"):
        synth.prepare_reader(skip,lang)
    assert len(calls)==1
