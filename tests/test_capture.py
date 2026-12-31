from concurrent.futures import Future
from types import SimpleNamespace
import wave

import numpy as np
import pytest

from dot.audio import Capture, Endpoint
from dot import audio, engines
from dot.signal import DetectionLevel, has_dynamics
from dot.speech_text import incomplete_opening


def test_output_only_uses_system_mapper_after_default_failure(monkeypatch):
    monkeypatch.setattr(audio.sd, "VIRTUAL", False)
    devices = [audio.Device("Windows WASAPI|headset", "headset", 16, 48000, 2, True)]
    monkeypatch.setattr(audio, "devices", lambda kind: devices)
    monkeypatch.setattr(audio.sd, "query_hostapis", lambda: [{"name": "MME", "devices": [0, 1]}], raising=False)
    monkeypatch.setattr(audio.sd, "query_devices", lambda: [
        {"name": "Speakers", "max_output_channels": 2, "default_samplerate": 48000},
        {"name": "Microsoft 声音映射器 - Output", "max_output_channels": 2, "default_samplerate": 44100}], raising=False)
    opened = []

    class Stream:
        active = False

        def __init__(self, *, device, **kwargs):
            opened.append(device)
            if device == 16:
                assert kwargs["extra_settings"].options == {"exclusive": False, "auto_convert": True}
                raise audio.sd.PortAudioError("Invalid device")
            assert "extra_settings" not in kwargs

        def start(self):
            self.active = True

        def abort(self, **kwargs):
            self.active = False

        def close(self, **kwargs):
            pass

    monkeypatch.setattr(audio.sd, "OutputStream", Stream)
    p = audio.Player()
    p.open()
    assert opened == [16, 1] and p.mapped and p.current.rate == 44100
    p.close()
    assert not p.mapped
    with pytest.raises(RuntimeError, match="Invalid device"):
        audio.Player(devices[0].key).open()
    assert opened == [16, 1, 16]


def test_input_fallback_binds_rate_before_first_callback_and_closes_failed_device(monkeypatch):
    devices = [audio.Device("Windows WASAPI|mic", "mic", 17, 48000, 2, True),
               audio.Device("MME|mic", "mic", 1, 44100, 1, True)]
    monkeypatch.setattr(audio, "devices", lambda kind: devices)
    calls = []

    class Stream:
        def __init__(self, *, device, callback, **options):
            if device == 17:
                assert options["extra_settings"].options["exclusive"] is False
            self.index = device
            self.callback = callback
            self.latency = .013

        def start(self):
            calls.append(("start", self.index))
            if self.index == 17:
                raise audio.sd.PortAudioError("Invalid device")
            self.callback(None, 441, None, None)

        def abort(self, **kwargs):
            calls.append(("abort", self.index))

        def close(self, **kwargs):
            calls.append(("close", self.index))

    monkeypatch.setattr(audio.sd, "InputStream", Stream)
    assert audio.probe_input(0) == (devices[1], .013, [441])
    assert calls == [("start", 17), ("close", 17), ("start", 1), ("abort", 1), ("close", 1)]
    calls.clear()
    with pytest.raises(RuntimeError, match="Invalid device"):
        audio.open_input(devices[0].key, lambda *args: None)
    assert calls == [("start", 17), ("close", 17)]
    with pytest.raises(RuntimeError, match="unavailable"):
        audio.open_input("old|not connected", lambda *args: None)


def test_japanese_token_spacing_preserves_english_and_numbers():
    rec = object.__new__(engines.Recognizer)
    rec.mix, rec.rec = None, None
    raw = SimpleNamespace(text="図書 館 まで 50 円 です。 Open AI 2025 2026", lang="<|ja|>", event="Speech")
    rec._infer = lambda model, x: raw
    assert rec.decode(np.ones(2400)).text == "図書館まで50円です。 Open AI 2025 2026"
    raw.lang = "<|ko|>"
    raw.text = "오늘 저녁에는 어떤 음식을 먹을까요?"
    assert rec.decode(np.ones(2400)).text == raw.text


def test_detection_uses_bounded_gain_and_preserves_input():
    v = DetectionLevel()
    signal = np.full(512, .001, dtype="f")
    raised = v.apply(signal)
    assert np.allclose(raised, .024) and np.all(signal == .001)
    loud = np.full(512, -.83, dtype="f")
    assert np.array_equal(v.apply(loud), loud)
    assert np.array_equal(v.apply(signal), signal)
    assert not has_dynamics(np.pad(np.ones(9000, dtype="f")*.02, (2400, 3600)))
    assert not has_dynamics(np.zeros(18000, dtype="f"))
    assert not has_dynamics(np.random.default_rng(42).standard_normal(24000).astype("f")*.008)


def test_openings_are_conservative():
    for text in ("请帮我把，", "我想问一下", "能不能先把", "Could you please?", "CAN YOU HELP ME WITH?",
                 "好，接下来请。", "第一个原因主要是因为…", "Read this, and then", "Okay, I need you to"):
        assert incomplete_opening(text)
    for text in ("", "好的", "帮我看看。", "请帮我把文件夹打开", "Could you please check my work?", "Stop.",
                 "好，接下来请回答。", "Read this and then stop.", "I know what to do."):
        assert not incomplete_opening(text)


def test_ambiguous_statements_leave_room_for_a_breath():
    from dot.speech_text import may_continue
    for text in ("这件事情我觉得", "在大厅里。", "I was about to", "駅に着いて", "이 부분은"):
        assert may_continue(text)
    for text in ("好的", "谢谢你。", "你听得见吗？", "请把文件读出来。", "你好！", "停", "Okay.",
                 "Can you say it again?", "はい。", "ありがとうございます。", "네.", "안녕하세요?"):
        assert not may_continue(text)


@pytest.mark.skipif(not engines.SENSE.is_dir(), reason="Uses the shipped SenseVoice samples")
@pytest.mark.parametrize("delay,extra", [(224,0), (288,384), (320,0), (480,0), (544,160), (672,0)])
def test_auto_pause_preserves_a_short_statement_while_manual_delays_stay_fixed(delay, extra):
    stop, complete, _ = run_clip("ko", 1., "Okay.", delay)
    held, uncertain, _ = run_clip("ko", 1., "在房子旁边。", delay)
    if len(complete.samples) > 4.6 * 16000:
        pytest.fail("Use a shorter test clip for the breath test")
    assert np.array_equal(complete.samples, uncertain.samples)
    assert abs((held - stop) / 16 - extra) <= 10


def test_fast_end_requires_correlated_request_and_does_not_erase_disagreement():
    from dot.speech_text import agree_on_end, closed_request
    assert agree_on_end("请把这个文件转成 PDF。", "请把这个文件转成PDF。")
    assert agree_on_end("Could you check my code?", "Could you check my code.")
    assert not agree_on_end("今天有3个任务吗？", "今天有4个任务吗？")
    assert not agree_on_end("请今天下午五点前不要将报告发给全部同事", "请今天下午五点前要将报告发给全部同事")
    assert not agree_on_end("你好。", "")
    for text in ("你能说英文吗？", "这杯是什么？", "请解释一下这行代码。", "Where is the folder?"):
        assert closed_request(text)
    for text in ("请帮我把", "你能告诉我怎么", "请检查一个", "请帮我检查一下", "如果你能打开文件吗？",
                 "打开文件，然后", "Could you help me with?", "Could you check the", "Read this."):
        assert not closed_request(text)


def test_automatic_pause_reverts_on_new_sound_and_ignores_late_results(monkeypatch):
    import dot.audio as audio
    vad = SimpleNamespace(is_speech_detected=lambda: True, empty=lambda: True)
    monkeypatch.setattr(audio, "detector", lambda ms: vad)
    v = Endpoint(544, on_candidate=lambda x: None, automatic=True)
    v.early = SimpleNamespace(is_speech_detected=lambda: False)
    samples = np.random.default_rng(19).normal(0,.05,4096).astype("f")
    v.blocks.append(samples)
    v.count = len(samples)
    v.short_pause = (0, len(samples)-v.AFTER, v.count)
    future = Future()
    v.candidate = (samples, future)
    quiet = np.zeros(512, "f")
    assert v._confirmed_short_pause(quiet) is None
    assert v.short_pause is not None
    assert v._confirmed_short_pause(quiet+.2) is None
    assert v.short_pause is None
    future.set_result(engines.Transcript("请检查一下文件。", "zh", "Speech", corroborated=True))
    assert v._confirmed_short_pause(quiet) is None


@pytest.mark.skipif(not engines.SENSE.is_dir(), reason="Uses installed ASR")
@pytest.mark.parametrize("delay,expect_shorter", [(544,True),(288,True),(224,False),(480,False),(672,False)])
def test_only_auto_can_use_an_agreed_complete_request(delay, expect_shorter):
    with wave.open(str(engines.SENSE/"test_wavs"/"ko.wav")) as f:
        x = np.frombuffer(f.readframes(f.getnframes()), "<i2").astype("f") / 32768
    x = np.pad(x,(3200,32000))
    def replay(confirmed, gated=False):
        voice_windows = []
        def on_candidate(samples):
            reply = Future()
            reply.set_result(engines.Transcript("你准备好了吗？","zh","Speech",corroborated=confirmed))
            return reply
        v = Endpoint(delay, on_candidate=on_candidate, needs_more=(lambda text: False) if gated else None,
                     on_voice=voice_windows.append, automatic=delay in (288,544))
        for pos in range(0,len(x),160):
            heard = v.feed(x[pos:pos+160])
            if heard is not None:
                left, right = v.voice_bounds
                assert voice_windows and np.array_equal(voice_windows[-1], heard[0][left:right])
                return pos,heard[0]
        pytest.fail("No speech detected")
    baseline, original = replay(False)
    faster, result = replay(True)
    assert np.array_equal(original, result)
    assert bool(faster < baseline) == expect_shorter
    assert replay(True, True)[0] == baseline


def run_clip(lang, scale, text, delay=320, *, gated=False):
    with wave.open(str(engines.SENSE / "test_wavs" / (lang+".wav"))) as file:
        x = np.frombuffer(file.readframes(file.getnframes()), "<i2").astype("f") / 32768
    y = np.pad(x*scale, (3200, 32000))
    candidates = []

    def predicted(sample):
        f = Future()
        if text is not None:
            f.set_result(SimpleNamespace(text=text))
        candidates.append(sample)
        return f

    v = Endpoint(delay, on_candidate=predicted, automatic=delay in (288,544),
                 needs_more=(lambda text: False) if gated else None)
    for i in range(0, len(y), 160):
        result = v.feed(y[i:i+160])
        if result is not None:
            audio, lag = result
            right = i + 160 - round(lag*16000)
            assert np.array_equal(y[right-len(audio):right], audio)
            assert np.array_equal(candidates[-1], audio)
            return i, Capture(audio, 0., 0., voice_bounds=v.voice_bounds), len(candidates)
    pytest.fail("No voice detected")


@pytest.mark.skipif(not engines.SENSE.is_dir(), reason="Uses the shipped SenseVoice samples")
def test_soft_voice_preserves_original_samples_and_speaker_bounds():
    _, cap, _ = run_clip("zh", .03, "Already complete.")
    assert len(cap.speech_only()) > 3*16000
    assert len(cap.samples)-len(cap.speech_only()) == Endpoint.BEFORE + Endpoint.AFTER
    assert np.max(np.abs(cap.samples)) < .03


@pytest.mark.skipif(not engines.SENSE.is_dir(), reason="Uses the shipped SenseVoice samples")
def test_prediction_merges_only_an_unfinished_opening():
    i1, first, n1 = run_clip("en", 1., "Already complete.", 288, gated=True)
    i2, both, n2 = run_clip("en", 1., "Could you please", 288, gated=True)
    assert i2 > i1 + 2 * 16000
    assert len(both.samples) > len(first.samples) + 2 * 16000 and n2 > n1
    assert np.array_equal(first.samples, both.samples[:len(first.samples)])
    assert run_clip("en", 1., None, 288, gated=True)[0] == i1  # never wait on unfinished ASR
    assert run_clip("en", 1., "Could you please", 224)[0] < i1


@pytest.mark.skipif(not engines.SENSE.is_dir(), reason="Uses the shipped SenseVoice samples")
@pytest.mark.parametrize("delay,extension", [(224, 0), (288, 384), (320, 0), (544, 160), (672, 0)])
def test_unfinished_opening_expires_without_changing_samples(delay, extension):
    send, initial, _ = run_clip("ko", 1., "Hello.", delay)
    delayed, held, _ = run_clip("ko", 1., "请帮我把", delay)
    assert abs((delayed-send)/16 - extension) <= 10
    assert np.array_equal(initial.samples, held.samples)


@pytest.mark.parametrize("sentence,voice,lang,use_light", [
    ("你好，今天过得怎么样？", "rvc:miku", "zh", True),
    ("文件已经放好了。", "sovits:milky_green", "zh", True),
    ("看看 Python 代码", "rvc:miku", "zh", False),
    ("我有 16 份报告。", "rvc:miku", "zh", False),
    ("ＡＢＣ数据", "rvc:miku", "zh", False),
    ("世界", "rvc:miku", "ja", False),
    ("今天天气很好。", "kokoro:3", "zh", False),
    ("？", "rvc:rin", "zh", False),
])
def test_alternate_reader_never_swallows_english_or_numbers(sentence, voice, lang, use_light):
    assert engines.light_mandarin(sentence, voice, lang) is use_light


@pytest.fixture
def mock_gpu_backend(monkeypatch):
    from dot import runtime

    monkeypatch.setattr(engines, "CUDA", True)
    monkeypatch.setattr(runtime, "_adaptive_memory", True)
    monkeypatch.setattr(runtime, "available_commit_mib", lambda: 8192)
    monkeypatch.setattr(runtime, "available_physical_mib", lambda: 4096)
    return runtime


def test_only_retry_local_gpu_allocation_failure(monkeypatch, mock_gpu_backend):
    events = []
    synth = engines.Synthesizer()
    synth.engines["kokoro"] = object()
    synth.converter = SimpleNamespace(close=lambda: events.append("closed"))

    def render(*args):
        events.append((synth.using_gpu, args))
        if synth.using_gpu:
            raise RuntimeError("CUDA error cudaErrorMemoryAllocation: out of memory")
        return "ok"

    monkeypatch.setattr(synth, "_render", render)
    assert synth.speak("你好", "rvc:miku") == "ok"
    assert not synth.using_gpu and not synth.engines and synth.converter is None
    assert len(events) == 3 and events[1] == "closed" and events[0][1] == events[-1][1]
    assert events[0][0] and not events[-1][0]


def test_do_not_retry_an_invalid_voice_or_a_failed_cpu(monkeypatch, mock_gpu_backend):
    synth = engines.Synthesizer()
    errors = []

    def fail(*args):
        errors.append(args)
        raise RuntimeError("Unknown voice")

    monkeypatch.setattr(synth, "_render", fail)
    with pytest.raises(RuntimeError, match="Unknown voice"):
        synth.speak("hello", "bad:id")
    assert len(errors) == 1 and synth.using_gpu

    def oom(*args):
        errors.append(args)
        raise MemoryError()

    monkeypatch.setattr(synth, "_render", oom)
    with pytest.raises(MemoryError):
        synth.speak("hello", "kokoro:0")
    assert len(errors) == 3 and not synth.using_gpu


def test_gpu_failure_under_pressure_does_not_allocate_a_second_model(monkeypatch, mock_gpu_backend):
    monkeypatch.setattr(mock_gpu_backend, "available_commit_mib", lambda: 2180)
    synth = engines.Synthesizer()
    attempts = []

    def oom(*args):
        attempts.append(synth.using_gpu)
        raise MemoryError()

    monkeypatch.setattr(synth, "_render", oom)
    with pytest.raises(mock_gpu_backend.SpeechMemoryLow):
        synth.speak("hello", "kokoro:0")
    assert attempts == [True] and not synth.using_gpu


@pytest.mark.parametrize("adaptive,available,voice", [
    (False, 2180, "kokoro:0"),
    (True, 2304, "kokoro:0"),
    (True, 2352, "bvp:kobe"),
    (True, 2304, "gsv:wang_qing"),
])
def test_failed_gpu_rechecks_headroom_after_close(monkeypatch, mock_gpu_backend, adaptive, available, voice):
    monkeypatch.setattr(mock_gpu_backend, "_adaptive_memory", adaptive)
    free = [2180]
    monkeypatch.setattr(mock_gpu_backend, "available_commit_mib", lambda: free[0])
    synth = engines.Synthesizer()
    synth.converter = SimpleNamespace(close=lambda: free.__setitem__(0, available))
    attempts = []

    def render(*args):
        attempts.append((synth.using_gpu, args))
        if synth.using_gpu:
            raise MemoryError()
        return "spoken"

    monkeypatch.setattr(synth, "_render", render)
    assert synth.speak("一起测试", voice, focus=(0, 2)) == "spoken"
    assert [gpu for gpu, _ in attempts] == [True, False]
    assert attempts[0][1] == attempts[1][1]
