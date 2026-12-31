"""Regression tests for other applications losing audio while using MayonakaVoice."""
from types import SimpleNamespace
import sys
import threading
import time

import numpy as np
import pytest

from dot import audio, engines, runtime
from dot.controller import Controller
from dot.settings import Settings


@pytest.fixture
def setup(monkeypatch):
    events = []
    ctrl = Controller(Settings(continuous=False, prosody=False), lambda name, data: events.append(name))
    ctrl.rec = SimpleNamespace(close=lambda: None)
    ctrl.synth = SimpleNamespace(engines={}, converter=None, using_gpu=False, force_cpu=False, casual=False,
                                 speak=lambda *a, **k: (np.full(960, .25, dtype=np.float32), 48000))
    ctrl._languages_primed = True
    monkeypatch.setattr(runtime, "available_commit_mib", lambda: 6000)
    monkeypatch.setattr(runtime, "available_physical_mib", lambda: 2000)
    try:
        yield ctrl, events
    finally:
        ctrl.close()


def test_startup_text_and_priming_never_open_an_output(setup, monkeypatch):
    ctrl, events = setup
    monkeypatch.setattr(audio.Player, "open", lambda self: pytest.fail("premature output device access"))
    ctrl._warm(ctrl.settings)
    assert ctrl.player.stream is None and "warm" in events
    ctrl._sync_output()
    ctrl._prime_player(ctrl._new_job("typed"))
    assert ctrl.player.stream is None and "sounddevice" not in sys.modules


@pytest.mark.parametrize("key", ["bvp:test", "gsv:test"])
def test_independent_voice_does_not_load_or_keep_unrelated_readers(setup, monkeypatch, key):
    ctrl, events = setup
    ctrl.settings.voice = key
    ctrl._languages_primed = False
    ctrl.synth.engines = dict.fromkeys(("kokoro", "plus", "supertonic", "laura"))
    calls = []
    ctrl.synth.speak = lambda *a, **kw: calls.append((a[1], kw["lang"]))
    monkeypatch.setattr(runtime, "can_preload", lambda: True)
    monkeypatch.setattr(ctrl, "_warm_languages", lambda: pytest.fail("unneeded readers"))
    ctrl._warm(ctrl.settings)
    assert "warm" in events and ctrl.synth.engines == {} and calls == [(key, "zh")]
    assert ctrl._base_engine(key) is None


@pytest.mark.parametrize("cross", [True, False])
def test_native_bvp_korean_skips_independent_reader(setup, monkeypatch, cross):
    ctrl, _ = setup
    ctrl.settings.voice = "bvp:test"
    ctrl.settings.cross_language = cross
    ctrl._warm(ctrl.settings)
    calls = []
    ctrl.synth.engine = lambda *a: calls.append(a)
    ctrl.synth.speak = lambda *a, **kw: calls.append(a)
    job = ctrl._new_job("typed")
    job.language = "ko"
    ctrl._prime_player(job)
    assert calls == []
    ctrl._complete(job, "ok")


@pytest.mark.parametrize("outcome", ["ok", "cancel", "failure", "noaudio"])
def test_render_releases_stream_and_preserves_text(setup, outcome):
    ctrl, events = setup
    ctrl._warm(ctrl.settings)
    job = ctrl._new_job("replay")
    calls = []

    def synth(*a, **kwargs):
        if not calls:
            assert ctrl.player.stream is None
            if outcome == "noaudio":
                raise RuntimeError("source unavailable")
        else:
            assert ctrl.player.stream is not None
            if outcome == "failure":
                raise RuntimeError("bad next chunk")
            if outcome == "cancel":
                ctrl.stop()
        calls.append(1)
        return np.full(1800, .25, dtype=np.float32), 48000

    ctrl.synth.speak = synth
    from dot.delivery import PROSODY
    ctrl._playback_parts = lambda *args: [("测试。", "kokoro:3", "zh", PROSODY["neutral"], True)] * 2
    ctrl._play(job, "测试。")
    assert job.audio_done.is_set() and ctrl.job is None
    assert ctrl.player.stream is None and ctrl.player.drained and not ctrl.player.buffer
    assert bool(job.error) == (outcome in ("failure", "noaudio"))
    assert job.stop.is_set() == (outcome == "cancel")
    assert len(calls) >= 1 or outcome == "noaudio"
    assert "sounddevice" not in sys.modules


def test_long_wait_after_early_phrase_does_not_hold_device(setup):
    ctrl, _ = setup
    ctrl.settings.casual = True
    ctrl._warm(ctrl.settings)
    job = ctrl._new_job("typed")
    job.lead = "我知道了。"
    t = threading.Thread(target=ctrl._play, args=(job, job.lead))
    t.start()
    try:
        deadline = time.perf_counter() + 3
        while time.perf_counter() < deadline and (ctrl.player.first is None or ctrl.player.stream is not None):
            time.sleep(.01)
        assert ctrl.player.first is not None and ctrl.player.stream is None
        assert not job.audio_done.is_set()
    finally:
        job.final_text = job.lead
        job.final_ready.set()
        t.join(3)
    assert not t.is_alive() and not job.error


@pytest.mark.parametrize("final,expected", [("检查完了。", ["检查完了。"]),
                                           ("还在检查。", ["检查完了。", "还在检查。"])])
def test_work_waits_for_exact_final_phrase_before_playing(setup, final, expected):
    ctrl, events = setup
    ctrl._warm(ctrl.settings)
    calls = []

    def render(text, *args, **kwargs):
        assert ctrl.player.stream is None
        calls.append(text)
        return np.full(1200, .35, dtype=np.float32), 24000

    ctrl.synth.speak = render
    job = ctrl._new_job("typed")
    ctrl._codex_event("delta", ("检查完", 1.))
    assert not job.opening_requested
    ctrl._codex_event("delta", ("检查完了。", 2.))
    ctrl._codex_event("delta", ("检查完了。结果", 2.1))
    fence = threading.Event()
    ctrl.audio.post(fence.set)
    assert fence.wait(3)
    assert calls == ["检查完了。"] and not job.reply_started and job.opening_audio is not None
    assert not job.received and "spoken" not in events and ctrl.player.stream is None
    ctrl._codex_event("answer", (final, 3.))
    assert job.audio_done.wait(3)
    assert not job.error and calls == expected and events.count("spoken") == 1
    assert job.opening_audio is None and ctrl.player.stream is None and job.received == 3.
    ctrl._complete(job, "ok")


@pytest.mark.parametrize("reason", ["habits", "cloud", "progress", "stopped", "muted"])
def test_work_opening_never_prepares_unwanted_audio(setup, reason):
    ctrl, _ = setup
    ctrl._warm(ctrl.settings)
    job = ctrl._new_job("typed")
    if reason == "cloud":
        job.settings.voice = "google:translate"
    if reason == "habits":
        job.settings.habits = True
    if reason == "muted":
        job.settings.auto_speak = False
    if reason == "stopped":
        job.stop.set()
    ctrl._codex_event("progress" if reason == "progress" else "delta", ("准备好了。", 1.))
    assert not job.opening_requested and not job.reply_started
    ctrl._complete(job, "ok")


def test_stop_discards_tentative_pcm(setup):
    ctrl, _ = setup
    ctrl._warm(ctrl.settings)
    job = ctrl._new_job("typed")
    ctrl._prepare_opening(job, "准备好了。", "")
    assert job.opening_audio is not None
    ctrl.stop()
    assert job.opening_audio is None and ctrl.player.stream is None
    ctrl._complete(job, "cancel")


def test_model_guards_check_commit_and_physical_memory_independently(monkeypatch):
    for commit, physical, expected in ((8000, 3500, True), (6000, 3500, False), (9000, 2000, False)):
        monkeypatch.setattr(runtime, "available_commit_mib", lambda: commit)
        monkeypatch.setattr(runtime, "available_physical_mib", lambda: physical)
        assert runtime.gpu_headroom() is expected
    for commit, physical in ((250, 1200), (2000, 1400), (8000, 327)):
        monkeypatch.setattr(runtime, "available_commit_mib", lambda: commit)
        monkeypatch.setattr(runtime, "available_physical_mib", lambda: physical)
        with pytest.raises(runtime.SpeechMemoryLow):
            runtime.require_memory(960)


def test_game_preference_keeps_cuda_unloaded_and_only_selected_readers(monkeypatch, setup):
    ctrl, _ = setup
    monkeypatch.setattr(runtime, "_active", None)
    monkeypatch.setattr(runtime, "_reserve_gpu", False)
    monkeypatch.setattr(runtime.os, "cpu_count", lambda: 20)
    monkeypatch.setattr(runtime, "available_physical_mib", lambda: 6000)
    monkeypatch.setattr(runtime, "available_commit_mib", lambda: 9000)
    assert runtime.can_preload() and runtime.asr_threads() == 4
    monkeypatch.setattr(runtime, "_adaptive_memory", True)
    runtime.configure_speech(reserve_gpu=True, adaptive_memory=True)
    assert runtime.reserving_gpu() and not runtime.can_preload() and runtime.asr_threads() == 2
    assert not runtime.setup()
    with pytest.raises(RuntimeError):
        runtime.configure_speech(reserve_gpu=False)
    ctrl.synth.engines = dict.fromkeys(("kokoro", "plus", "yue", "melo"))
    ctrl._release_idle_voices("kokoro:3", "zh")
    assert list(ctrl.synth.engines) == ["kokoro"]


@pytest.mark.parametrize("cores,n", [(None, 2), (1, 1), (12, 2), (16, 4), (32, 4)])
def test_asr_pool_is_bounded_even_on_large_computers(monkeypatch, cores, n):
    monkeypatch.setattr(runtime.os, "cpu_count", lambda: cores)
    monkeypatch.setattr(runtime, "_reserve_gpu", False)
    assert runtime.asr_threads() == n


def test_low_budget_does_not_attempt_gpu_then_cpu(monkeypatch):
    monkeypatch.setattr(engines, "CUDA", True)
    monkeypatch.setattr(runtime, "available_commit_mib", lambda: 1200)
    synth = engines.Synthesizer()
    monkeypatch.setattr(synth, "_render", lambda *a: pytest.fail("must not allocate any new model"))
    with pytest.raises(runtime.SpeechMemoryLow):
        synth.speak("测试", "rvc:miku")
    assert not synth.force_cpu


def test_reclaim_previous_language_before_loading_korean(monkeypatch):
    # Reproduce a cold Korean reader after Mandarin, English and Japanese:
    # plenty of commit but less than 512 MiB of immediately usable RAM.
    from dot import languages
    synth = engines.Synthesizer()
    synth.converter = object()
    saved = synth.converter
    synth.engines = {"kokoro": object(), "plus": object()}
    monkeypatch.setattr(runtime, "available_commit_mib", lambda: 5500)
    monkeypatch.setattr(runtime, "available_physical_mib",
                        lambda: 447 if "plus" in synth.engines else 587)
    class Reader:
        def __init__(self):
            assert list(synth.engines) == ["kokoro"]
    monkeypatch.setattr(languages, "Laura", Reader)
    assert isinstance(synth.engine("laura"), Reader)
    assert set(synth.engines) == {"kokoro", "laura"} and synth.converter is saved


def test_dropping_readers_cannot_bypass_the_memory_floor(monkeypatch):
    synth = engines.Synthesizer()
    synth.engines = dict.fromkeys(("kokoro", "plus", "yue"))
    monkeypatch.setattr(runtime, "available_physical_mib", lambda: 465)
    monkeypatch.setattr(runtime, "available_commit_mib", lambda: 7000)
    monkeypatch.setattr(engines, "build_tts", lambda *a, **k: pytest.fail("unexpected load"))
    with pytest.raises(runtime.SpeechMemoryLow):
        synth.engine("supertonic")
    assert not synth.engines and not synth.force_cpu


def test_no_eviction_when_reusing_a_loaded_reader(monkeypatch):
    synth = engines.Synthesizer()
    synth.engines = {"kokoro": object(), "plus": object()}
    monkeypatch.setattr(runtime, "available_physical_mib", lambda: 480)
    assert synth.engine("kokoro") is synth.engines["kokoro"]
    assert len(synth.engines) == 2


def test_dont_evict_active_readers_for_optional_preloads(setup, monkeypatch, tmp_path):
    ctrl, _ = setup
    ctrl.settings.cross_language = False
    ctrl.synth.engines = {"kokoro": object()}
    monkeypatch.setattr(engines, "SUPER", tmp_path)
    monkeypatch.setattr(engines, "YUE", tmp_path)
    monkeypatch.setattr(runtime, "available_physical_mib", lambda: 951)
    ctrl.synth.speak = lambda *a, **k: pytest.fail("optional reader loaded under physical pressure")
    ctrl._warm_languages()
    assert not ctrl._languages_primed and list(ctrl.synth.engines) == ["kokoro"]
    monkeypatch.setattr(runtime, "available_physical_mib", lambda: 3100)
    monkeypatch.setattr(runtime, "available_commit_mib", lambda: 2100)
    ctrl._warm_languages()
    assert not ctrl._languages_primed and list(ctrl.synth.engines) == ["kokoro"]


def test_reclaim_idle_models_even_with_a_large_page_file(setup, monkeypatch):
    ctrl, _ = setup
    ctrl.synth.engines = dict.fromkeys(("kokoro", "plus", "laura", "yue"))
    monkeypatch.setattr(runtime, "available_commit_mib", lambda: 8000)
    monkeypatch.setattr(runtime, "available_physical_mib", lambda: 520)
    ctrl._release_idle_voices("rvc:miku", "ko")
    assert set(ctrl.synth.engines) == {"kokoro", "laura"}
    assert not ctrl._languages_primed


def test_memory_pressure_defers_until_idle_and_preserves_typed_turns(setup, monkeypatch):
    ctrl, events = setup
    ctrl.rec = None
    monkeypatch.setattr(runtime, "available_commit_mib", lambda: 800)
    ctrl._warm(ctrl.settings)
    assert ctrl._deferred == "all" and events == ["audio_postponed"] and ctrl.player is None
    job = ctrl._new_job("typed")
    # Recheck when an answer arrives. Deferring ASR must not mute a typed turn.
    assert ctrl.settings.auto_speak and job.settings.auto_speak
    ctrl._idle_audio()
    assert events == ["audio_postponed"]
    ctrl._complete(job, "ok")
    ctrl._idle_audio()
    assert "audio_ready_again" not in events
    ctrl.rec = SimpleNamespace(close=lambda: None)
    monkeypatch.setattr(runtime, "available_commit_mib", lambda: 4600)
    ctrl._idle_audio()
    assert not ctrl._deferred and events[-1] == "audio_ready_again"
    assert ctrl._new_job("typed").settings.auto_speak
    ctrl.job = None
