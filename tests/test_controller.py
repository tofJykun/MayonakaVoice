from types import SimpleNamespace
import threading
import time
import numpy as np
import pytest
from dot.controller import Controller
from dot.settings import Settings
from dot.audio import Capture


@pytest.fixture
def local():
    calls, events = [], []
    c = Controller(Settings(review=True), lambda name, data: events.append((name,data)))
    def decode(samples):
        calls.append(samples.copy())
        return SimpleNamespace(text=f"test {len(samples)}",language="en")
    c.rec=SimpleNamespace(decode=decode,close=lambda:None)
    try:
        yield c,calls,events
    finally:
        c.close()


def test_prediction_must_match_entire_audio(local):
    ctrl,calls,events = local
    a = np.arange(4000,dtype=np.float32)
    job = ctrl._new_job("listen")
    ctrl._predict(job,a.copy())
    job.prediction[1].result(timeout=2)
    assert not events
    ctrl._transcribe(job,Capture(a,0.,0.))
    assert len(calls)==1 and ctrl.job is None
    assert ("review",("test 4000","en")) in events
    assert events[-1][1][0]=="review"
    job = ctrl._new_job("listen")
    ctrl._predict(job,a.copy())
    job.prediction[1].result(timeout=2)
    changed=a.copy()
    changed[-1]=0.
    ctrl._transcribe(job,Capture(changed,0.,0.))
    assert len(calls)==3 and calls[-1][-1]==0.
    job=ctrl._new_job("listen")
    ctrl._predict(job,a.copy())
    job.prediction[1].result(timeout=2)
    ctrl._transcribe(job,Capture(a[:3500],0.,0.))
    assert ("review",("test 3500","en")) in events and len(calls)==5


def test_overflow_requires_review_and_cancel_never_sends(local):
    ctrl,calls,events=local
    ctrl.settings.review=False
    a=np.ones(3000,dtype=np.float32)
    first=ctrl._new_job("listen")
    ctrl._transcribe(first,Capture(a,0,0,1))
    assert events[-1][1][0]=="review"
    job=ctrl._new_job("listen")
    ctrl._predict(job,a.copy())
    ctrl.stop()
    ctrl._transcribe(job,Capture(a,0,0))
    assert events[-1][1][0]=="cancel"
    assert not any(key=="user" for key,_ in events)


def test_two_readings_only_reach_review_for_an_accepted_ungated_turn(local):
    ctrl,_,events=local
    audio=np.ones(4000,dtype=np.float32)
    def transcribe(samples):
        return SimpleNamespace(language="en", text="为了避 sunny tomorrow.", alternate="Will it be sunny tomorrow?")
    ctrl.rec.decode=transcribe
    job=ctrl._new_job("listen")
    ctrl._transcribe(job,Capture(audio,0.,0.))
    assert ("review",("Will it be sunny tomorrow?","en","为了避 sunny tomorrow.")) in events
    events.clear()
    from dot.wake import WakeGate
    job=ctrl._new_job("listen")
    job.gate=WakeGate("晓夜")
    ctrl._transcribe(job,Capture(audio,0.,0.))
    assert not any(name in ("user","review") for name,_ in events)
    ctrl.rec.decode=lambda _: SimpleNamespace(language="zh",text="晓夜，请打开会议记录。",
                                             alternate="宵夜，请打开会议纪要。")
    job=ctrl._new_job("listen")
    job.gate=WakeGate("晓夜")
    ctrl._transcribe(job,Capture(audio,0.,0.))
    assert ("review",("请打开会议记录。","zh")) in events
    assert not any(name=="user" for name,_ in events)


def test_alternative_receives_glossary_and_collapses_if_text_matches(local):
    ctrl,_,events=local
    ctrl.settings.glossary={"甲":"声","乙":"声"}
    ctrl.rec.decode=lambda _: SimpleNamespace(language="zh",text="乙音",alternate="甲音")
    job=ctrl._new_job("listen")
    ctrl._transcribe(job,Capture(np.ones(4000,dtype=np.float32),0.,0.))
    assert ("review",("声音","zh")) in events


def test_late_answer_after_stop_never_speaks(local):
    ctrl,calls,events=local
    job=ctrl._new_job("typed")
    ctrl.stop()
    ctrl._codex_event("answer",("not this",time.perf_counter()))
    assert not job.reply_started and not any(k=="answer" for k,_ in events)
    ctrl._complete(job,"cancel")


def test_optional_engines_recheck_budget_and_reuse_work(local, monkeypatch, tmp_path):
    from dot import engines, runtime
    ctrl, _, _ = local
    ctrl.settings.cross_language = False
    calls = []
    loaded = {"kokoro": object()}

    def render(text, name, lang):
        calls.append(lang)
        loaded[name.partition(":")[0]] = object()

    ctrl.synth = SimpleNamespace(engines=loaded, speak=render, converter=None)
    monkeypatch.setattr(engines, "SUPER", tmp_path)
    monkeypatch.setattr(engines, "YUE", tmp_path)
    memory = iter((2650, 2550, 2900))
    monkeypatch.setattr(runtime, "available_physical_mib", lambda: 4096)
    monkeypatch.setattr(runtime, "available_commit_mib", lambda: next(memory))
    ctrl._warm_languages()
    assert calls == ["ja"] and not ctrl._languages_primed
    ctrl._warm_languages()
    assert calls == ["ja", "yue"] and ctrl._languages_primed
    ctrl._warm_languages()
    assert calls == ["ja", "yue"]


def test_optional_languages_do_not_overcommit(local, monkeypatch, tmp_path):
    from dot import engines, runtime
    ctrl, _, _ = local
    ctrl.synth = SimpleNamespace(engines={}, speak=lambda *a, **k: pytest.fail("low memory"), converter=None)
    monkeypatch.setattr(engines, "SUPER", tmp_path)
    monkeypatch.setattr(engines, "YUE", tmp_path)
    monkeypatch.setattr(runtime, "available_commit_mib", lambda: 1600)
    ctrl._warm_languages()
    assert not ctrl._languages_primed


def test_idle_model_eviction_keeps_selected_and_spoken_languages(local, monkeypatch):
    from dot import runtime
    ctrl, _, _ = local
    loaded = dict.fromkeys(["kokoro", "melo", "supertonic", "yue"], True)
    ctrl._languages_primed = True
    ctrl.synth = SimpleNamespace(engines=loaded, converter=None)
    monkeypatch.setattr(runtime, "available_commit_mib", lambda: 3000)
    monkeypatch.setattr(runtime, "available_physical_mib", lambda: 2048)
    ctrl._release_idle_voices("rvc:miku", "ja")
    assert len(loaded) == 4 and ctrl._languages_primed
    monkeypatch.setattr(runtime, "available_commit_mib", lambda: 900)
    ctrl._release_idle_voices("rvc:miku", "ja")
    assert set(loaded) == {"kokoro", "supertonic"} and not ctrl._languages_primed
    ctrl._release_idle_voices("rvc:miku", "zh")
    assert set(loaded) == {"kokoro"}


def test_only_first_final_triggers_playback(local):
    ctrl,calls,events=local
    job=ctrl._new_job("typed")
    trigger=threading.Event()
    queued=[]
    ctrl._play=lambda current,text:(queued.append(text),trigger.set())
    ctrl._codex_event("answer",("A",1.))
    ctrl._codex_event("answer",("B",2.))
    assert trigger.wait(2)
    assert queued==["A"]
    ctrl._complete(job,"ok")


@pytest.mark.parametrize("attempted,expected", [(False,"unsent"),(True,"error")])
def test_no_retry_after_ambiguous_delivery(local,attempted,expected):
    ctrl,calls,events=local
    def turn(text, **kwargs):
        if attempted:
            kwargs["ready"](time.perf_counter())
        raise RuntimeError("connection error")
    ctrl.codex.turn=turn
    ctrl._ask(ctrl._new_job("typed"),"hello")
    assert events[-1][0]=="done" and events[-1][1][0]==expected


@pytest.mark.parametrize("state,expected", [("missing","profile_error"),("broken","profile_error"),
                                           ("different","filtered"),("same","review")])
def test_speaker_filter_fails_closed(local,state,expected):
    ctrl,calls,events=local
    ctrl.settings.speaker_filter=True
    ctrl.settings.speaker_profile = "" if state=="missing" else "fake"
    def match(*args):
        if state=="broken":
            raise OSError("Cannot read")
        return state=="same"
    ctrl.speaker=SimpleNamespace(matches=match)
    ctrl._transcribe(ctrl._new_job("hold"),Capture(np.ones(40000),0,0))
    assert events[-1][1][0]==expected
    assert len(calls)==int(state=="same") and all(k!="user" for k,v in events)


@pytest.mark.parametrize("change", ["none", "sample", "bound", "profile", "threshold", "owner", "failure"])
def test_speaker_prediction_requires_exact_utterance_and_profile(local, change):
    ctrl, calls, events = local
    ctrl.settings.speaker_filter = True
    ctrl.settings.speaker_profile = "test"
    comparisons = []

    def matches(samples, profile, threshold):
        comparisons.append((len(samples), profile, threshold))
        if change == "failure":
            raise OSError("profile unavailable")
        return len(comparisons) == 1

    ctrl.speaker = SimpleNamespace(matches=matches)
    job = ctrl._new_job("listen")
    source = np.arange(42000, dtype=np.float32)
    ctrl._predict(job, source.copy())
    ctrl._predict_voice(job, source[1000:-1000].copy())
    check = job.voice_check[-1]
    if change == "failure":
        with pytest.raises(OSError):
            check.result(timeout=2)
    else:
        assert check.result(timeout=2)
    assert not events
    if change == "sample":
        source[2000] = -1
    if change == "profile":
        job.settings.speaker_profile = "replacement"
    if change == "threshold":
        job.settings.speaker_threshold += .025
    if change == "owner":
        ctrl.speaker = SimpleNamespace(matches=matches)
    cap = Capture(source, 0, 0, voice_bounds=(1001 if change == "bound" else 1000, 41000))
    ctrl._transcribe(job, cap)
    assert job.voice_check is None and not any(k == "user" for k, _ in events)
    assert len(comparisons) == (1 if change in ("none", "failure") else 2)
    expected = {"none": "review", "failure": "profile_error"}.get(change, "filtered")
    assert events[-1][1][0] == expected
    assert any(k == "review" for k, _ in events) == (change == "none")
