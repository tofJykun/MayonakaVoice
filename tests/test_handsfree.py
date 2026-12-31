"""No microphones, paid requests or system audio. Real capture, network and GUI worker scheduling."""
from types import SimpleNamespace
import threading
import time

import numpy as np
import pytest
from dot import audio
from dot.controller import Controller
from dot.handsfree import Conversation, Heard
from dot.settings import Settings


def until(condition, timeout=2.5):
    deadline = time.monotonic()+timeout
    while not condition():
        if time.monotonic() > deadline:
            pytest.fail("Timed out waiting for worker")
        time.sleep(.005)


class FakeMic:
    def __init__(self, *a, **kw):
        self.ready = threading.Event()
        self.closed = threading.Event()
        self.cancelled = threading.Event()

    def capture(self, **kw):
        self.callback = kw["on_utterance"]
        self.accepting = kw["accepting"]
        kw["on_open"](None)
        self.ready.set()
        self.cancelled.wait(6)
        self.closed.set()


def test_shutdown_joins_the_conversation_even_if_capture_just_released_it():
    calls = []
    worker = SimpleNamespace(thread=SimpleNamespace(join=lambda seconds: calls.append(("join",seconds))))
    class Finishing:
        player = rec = synth = None
        predictor = SimpleNamespace(shutdown=lambda **kwargs: calls.append(("shutdown",kwargs)))
        snapshot = SimpleNamespace(worker=worker)

        @property
        def _handsfree(self):
            current, self.snapshot = self.snapshot, None
            return current

    Controller._release_audio(Finishing())
    assert calls == [("join",2.), ("shutdown",dict(wait=True,cancel_futures=True))]


@pytest.fixture
def chat(monkeypatch):
    mic = FakeMic()
    monkeypatch.setattr(audio,"Microphone",lambda *a:mic)
    cfg = Settings(auto_speak=False)
    seen, calls, results = [], [], []
    ctrl = Controller(cfg, lambda k, v:seen.append((k,v)), silent_test=True)
    ctrl.rec = SimpleNamespace(close=lambda:None,
                               decode=lambda _: SimpleNamespace(text=results.pop(0),language="zh"))
    release = threading.Event()
    def turn(text, **options):
        calls.append(text)
        options["ready"](time.perf_counter())
        release.wait(4)
        ctrl._codex_event("answer",("收到",time.perf_counter()))
        return "收到"
    ctrl.codex.turn = turn
    def start():
        ctrl.converse()
        assert mic.ready.wait(2)
        return ctrl._handsfree
    def say(text, dropped=0):
        if mic.accepting() and not dropped:
            results.append(text)
        return mic.callback(audio.Capture(np.ones(16000, np.float32),time.perf_counter(),.02,dropped))
    try:
        yield SimpleNamespace(ctrl=ctrl, start=start, say=say, cfg=cfg, release=release,
                              seen=seen,calls=calls,mic=mic)
    finally:
        release.set()
        ctrl.close()


def test_wait_and_next_utterance_are_serial_and_stay_on_same_stream(chat):
    stream = chat.start()
    chat.say("第一句")
    until(lambda: len(chat.calls)==1)
    chat.say("第二句")
    chat.say("第三句")
    assert chat.calls==["第一句"] and len(stream.pending)==2
    assert [v[0] for k,v in chat.seen if k=="user"]==["第一句"]
    chat.release.set()
    until(lambda: len(chat.calls)==3 and not stream.busy)
    assert chat.calls==["第一句","第二句","第三句"] and not stream.pending
    assert not chat.mic.closed.is_set() and chat.ctrl.job is stream.turn
    chat.ctrl.stop()
    until(lambda: chat.ctrl.job is None and chat.mic.closed.is_set())
    assert chat.ctrl._handsfree is None
    assert len([v for k,v in chat.seen if k=="done"])==1


def test_audio_can_resume_while_microphone_remains_open(chat,monkeypatch):
    chat.cfg.auto_speak=True
    chat.ctrl._deferred="output"
    stream=chat.start()
    assert stream.turn.settings.auto_speak  # a deferred output must still retry on reply
    monkeypatch.setattr("dot.runtime.available_commit_mib",lambda:4800)
    monkeypatch.setattr("dot.runtime.available_physical_mib",lambda:1350)
    def recover(cfg):
        assert cfg.auto_speak and chat.ctrl._retrying_audio
        chat.ctrl._deferred=""
    monkeypatch.setattr(chat.ctrl,"_warm",recover)
    chat.ctrl._idle_audio()
    assert ("audio_ready_again",None) in chat.seen
    sent=[]
    monkeypatch.setattr(chat.ctrl,"_dispatch_voice",lambda job,text:sent.append(job.settings.auto_speak))
    chat.say("测试恢复")
    assert sent == [True]
    chat.ctrl._deferred="output"
    chat.ctrl._idle_audio()
    assert chat.ctrl._deferred=="output"
    stream.finished(stream.turn,"ok")
    chat.say("重试所选音色或使用系统语音")
    assert sent == [True,True]
    stream.finished(stream.turn,"ok")


def test_waiting_still_requires_wake_and_rejects_echo_or_overflows(chat,monkeypatch):
    chat.cfg.proactive=False
    stream=chat.start()
    chat.say("我现在要去开会了。")
    chat.say("晓夜。")
    chat.say("第一句")
    until(lambda: chat.calls==["第一句"])
    chat.say("这是和别人说的。")
    chat.say("小夜，第二句。")
    chat.say("小夜，有丢帧。",2)
    assert [h.text for h in stream.pending]==["第二句。"]
    previous=stream.accepting()
    stream.pause("playback")
    assert not stream.accepting()
    chat.say("晓夜，扬声器里的内容。")
    stream.resume("playback")
    assert not stream.accepting()
    until(stream.accepting)
    assert stream.accepting()!=previous
    assert all(t not in str(chat.seen) for t in ("别人","开会","丢帧","扬声器"))
    chat.release.set()
    until(lambda: len(chat.calls)==2)
    assert chat.calls==["第一句","第二句。"]


def test_expiry_with_no_reordering_and_bounded_queue(chat):
    stream=chat.start()
    chat.say("一")
    until(lambda: chat.calls==["一"])
    stream.submit(Heard("太久以前","zh",1.,1,time.perf_counter()-60))
    for text in ("二","三","四","五"):
        chat.say(text)
    assert [h.text for h in stream.pending]==["二","三","四"]
    assert ("queue_expired",1) in chat.seen and ("queue_full",None) in chat.seen
    chat.release.set()
    until(lambda: len(chat.calls)==4)
    assert chat.calls==["一","二","三","四"]


def test_stop_while_waiting_drops_buffer_and_closes_mic(chat):
    stream=chat.start()
    chat.say("一")
    until(lambda: chat.calls==["一"])
    chat.say("二")
    chat.ctrl.stop()
    assert not stream.pending and not stream.accepting()
    assert chat.mic.closed.wait(2)
    chat.release.set()
    until(lambda: chat.ctrl.job is None)
    assert chat.calls==["一"]
    assert len([v for k,v in chat.seen if k=="done"])==1


def test_approval_pauses_capture_and_discards_buffer(chat):
    stream=chat.start()
    chat.say("一")
    chat.say("二")
    stream.pause("approval")
    assert not stream.pending
    stream.pause("playback")
    stream.resume("approval")
    assert not stream.accepting()
    stream.resume("playback")
    until(stream.accepting)
    chat.release.set()
    until(lambda: not stream.busy)
    assert chat.calls==["一"]


@pytest.mark.parametrize("options", [dict(review=True), dict(continuous=False), dict(listen_ahead=False),
                                     dict(mic="app|example",review_app=True)])
def test_review_or_single_shot_does_not_background_listen(chat,options):
    for k,v in options.items():
        setattr(chat.cfg,k,v)
    calls=[]
    chat.ctrl.listen=lambda:calls.append(True)
    chat.ctrl.converse()
    assert calls==[True] and not chat.ctrl._handsfree


def test_capture_stopped_on_session_error(chat):
    def fail(*a,**kw):
        raise RuntimeError("Simulated connection error")
    chat.ctrl.codex.turn=fail
    stream=chat.start()
    chat.say("一")
    until(lambda: chat.mic.closed.is_set() and chat.ctrl.job is None)
    assert not stream.accepting() and not stream.pending
    assert any(event=="done" and payload[0]=="unsent" for event,payload in chat.seen)


def test_reader_failure_is_recoverable_without_a_phantom_turn(chat,monkeypatch):
    def fail(**kwargs):
        raise RuntimeError("Microphone unplugged")
    monkeypatch.setattr(chat.mic,"capture",fail)
    chat.ctrl.converse()
    until(lambda: chat.ctrl.job is None)
    assert [d[:3] for k,d in chat.seen if k=="done"]==[("error","listen","Microphone unplugged")]
