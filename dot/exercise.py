"""Opt-in desktop integration test. Never connects to Codex or sends live microphone data."""
from __future__ import annotations

import threading
from time import perf_counter as clock, sleep


def exercise(report, voice, make_app):
    import numpy as np
    import soxr
    from PySide6.QtCore import Qt, QEvent
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication
    from . import audio
    from .window import Window
    from .settings import Settings

    def check(value, why):
        if not value:
            raise RuntimeError(why)

    app = make_app()
    win = Window(Settings(voice=voice, continuous=True, review=True,
                          adaptive_memory=report.get("adaptive_memory", False)), autostart=False,
                 writable=False, silent_test=True)
    ctrl = win.ctrl
    # Deliberately disable real Codex before touching the microphone, even on failure.
    ctrl.codex.close()
    phases, events, sends = [], [], []
    def observe(kind, data):
        if kind in ("phase", "done", "timing", "audio_error", "level"):
            events.append(kind)
        if kind == "phase":
            phases.append(data)
        if kind == "done":
            report.setdefault("finished_jobs",[]).append(list(data))

    class Loopback:
        active = False
        rpc = None
        selected = ""
        def list(self, *args):
            return [], None
        def close(self):
            pass
        def cancel(self):
            pass
        def turn(self, text, *, request_handler, ready, cancelled, casual, fast_tier):
            check(not casual and not fast_tier, "Unexpected mode for work-mode replay")
            check("项目" in text and "文件" in text, "Unexpected test transcript")
            check("[[v" not in text and "MayonakaVoice" not in text and "指南" not in text,
                  "Unrequested guide in a normal work turn")
            report["plain_work_input"] = True
            sends.append(text)
            ready(clock())
            sleep(.4)
            reply = "这三个文件我都检查过了，目前还没有发现明显的问题，可以继续。"
            ctrl._codex_event("answer",(reply,clock()))
            return reply

    ctrl.codex = Loopback()
    win.bus.occurred.connect(observe, Qt.QueuedConnection)
    def until(ok, description, timeout=15):
        limit = clock() + timeout
        while clock() < limit:
            app.processEvents()
            if ok():
                return
            if win.last_error or (win.last_notice and "操作未完成" in win.last_notice):
                raise RuntimeError(win.last_error or win.last_notice)
            sleep(.003)
        raise TimeoutError(f"{description}: phase {win.phase}, events {events[-8:]}, continuous {win.continue_listening}")

    if not getattr(audio.sd, "VIRTUAL", False):
        raise RuntimeError("Desktop exercise must run on the simulated audio backend")
    original_input = audio.sd.InputStream
    active = []
    try:
        win.show()
        win.activateWindow()
        win.loaded = True
        win.update_controls()
        tick = clock()
        ctrl.warm()
        until(lambda:win.warm, "voice warm-up", 90)
        report.update(warm_ms=round((clock()-tick)*1000), cuda=ctrl.gpu,
                      gui_size=[win.width(),win.height()], bilingual_asr=ctrl.rec.mix is not None)
        if ctrl.synth.converter:
            from .ort import runtime
            report["shared_runtime"] = runtime().version
        report["loaded_voices"] = list(ctrl.synth.engines)
        if ctrl.synth.converter:
            report["conversion_provider"] = ctrl.synth.converter.provider
        win.lang.click()
        check("talking" in win.talk.text(), "English not applied")
        win.lang.click()
        check("对话" in win.talk.text(), "Chinese not applied")
        report["bilingual_gui"] = True

        check(ctrl.player.stream is None, "Idle window held an audio stream")
        report["idle_device_released"] = True
        # Cancel a virtual silent microphone before recognition.
        win.talk.click()
        until(lambda:"listening" in phases and "level" in events, "virtual microphone callback")
        win.talk.click()
        until(lambda:not ctrl.job and win.phase=="idle" and win.preview.isEnabled(), "microphone cancel")
        check(not sends and not win.entry.toPlainText(), "An ambient transcript was used")
        report["microphone_cancel"] = True

        # Generate the test request using the same installed voice engine on its owner thread.
        values, signal = [], threading.Event()
        def render():
            values.append(ctrl.synth.speak("请检查一下这个项目里面最新修改的这三个文件有没有明显的错误。", "kokoro:3"))
            signal.set()
        ctrl.audio.post(render)
        until(signal.is_set, "replay source")
        x, sample_rate = values.pop()
        device, latency, _ = audio.probe_input()
        # Reuse the same virtual format for the deterministic replay.
        win.cfg.mic = device.key
        data = np.pad(soxr.resample(x, sample_rate, device.rate), (device.rate//4, 2*device.rate))
        last = int(np.flatnonzero(np.abs(data) > .012 * np.max(np.abs(data)))[-1]) / device.rate
        n = device.rate//100
        blocks = np.repeat(data[:,None], device.channels, axis=1)
        replay = []
        class Status:
            input_overflow = False
        class SoundTime:
            currentTime = 100.
            inputBufferAdcTime = 100. - latency - n / device.rate
        class Replay:
            def __init__(self, *args, callback, **kwargs):
                self.callback = callback
                self.latency = latency
                self.stopped = threading.Event()
                self.active = False
                active.append(self)
            def start(self):
                self.active = True
                self.thread = threading.Thread(target=self.pump, daemon=True)
                self.thread.start()
            def pump(self):
                origin = clock()
                replay.append(origin + last)
                for pos in range(0,len(data)-n,n):
                    due = origin + (pos+n)/device.rate + latency
                    if self.stopped.wait(max(0., due-clock())):
                        return
                    self.callback(blocks[pos:pos+n], n, SoundTime(), Status())
                silence = np.zeros((n, device.channels), dtype=np.float32)
                while not self.stopped.wait(.01):
                    self.callback(silence, n, SoundTime(), Status())
                self.active = False
            def abort(self, **kw):
                self.stopped.set()
                self.active = False
            def close(self, **kw):
                self.abort()
                self.thread.join(1)
        audio.sd.InputStream = Replay

        def key(code, kind):
            ev = QKeyEvent(kind,code,Qt.NoModifier)
            QApplication.sendEvent(win,ev)
        check(QApplication.activeWindow() is win, "The test window did not receive focus")
        key(Qt.Key_F8,QEvent.KeyPress)
        until(lambda:win.phase=="hold" and len(replay)==1,"push to talk")
        until(lambda:clock()>replay[0]+.10,"manual speech",20)
        key(Qt.Key_F8,QEvent.KeyRelease)
        until(lambda:win.entry.toPlainText() and not ctrl.job and win.phase=="idle" and win.preview.isEnabled(),"manual review",10)
        check("文件" in win.entry.toPlainText() and not sends, "Review must not send")
        report["manual_review"] = True
        win.entry.clear()
        win.cfg.review = False
        # Only exercise opt-in matching on this generated recording. No profile
        # from the real microphone is used or retained in settings or the report.
        from .speaker import Speaker
        ctrl.speaker = Speaker()
        generated = soxr.resample(x, sample_rate, 16000)
        win.cfg.speaker_profile = ctrl.speaker.enroll(generated)
        win.cfg.speaker_filter = True
        report["synthetic_speaker_filter"] = True
        win.talk.click()
        until(lambda:win.phase=="listening" and len(replay)==2, "hands-free listening")
        until(lambda:win.timing and len(sends)==1 and ctrl.player.first, "first voiced playback",25)
        measured = (ctrl.player.first - replay[1])*1000 - win.timing["codex"]
        report.update(end_to_start_ms=round(measured,1), gui_timing=win.timing, input_ms=round(latency*1000),
                      input_host=device.key.partition("|")[0], output_host=ctrl.player.current.key.partition("|")[0],
                      playback_ms=round(ctrl.player.last_latency*1000), chars_in=30, chars_out=30,
                      source="Real-time generated 30-character replay through capture callback and Qt controller",
                      reply="Fixed local 30-character reply with a measured 400 ms simulated service delay",
                      output="Virtual 10 ms callback clock, 22 ms simulated input and output latency")
        def next_turn():
            session = ctrl._handsfree
            return len(replay)==2 and win.phase=="listening" and session and not session.busy and session.accepting()
        until(next_turn, "automatic next turn",30)
        report["hands_free_one_stream"] = True
        check(ctrl.player.stream is None, "Playback stream left open between replies")
        report["released_before_next_input"] = True
        report["output_underruns"] = ctrl.player.underruns
        report["max_queue_gap_ms"] = round(ctrl.player.max_gap_ms, 1)
        report["cuda"] = ctrl.gpu
        report["cpu_fallback"] = ctrl.synth.force_cpu
        check(len(win.messages)==2 and len(sends)==1,"Unexpected message count")
        key(Qt.Key_Escape,QEvent.KeyPress)
        until(lambda:not ctrl.job and not win.continue_listening and win.preview.isEnabled() and win.phase=="idle","stop hands-free")
        report["hands_free_resume"] = True
        win.preview.click()
        until(lambda:win.phase=="speaking" and ctrl.player.first,"preview playback")
        tick = clock()
        key(Qt.Key_Escape,QEvent.KeyPress)
        check(not ctrl.player.buffer, "Esc did not clear the playback queue immediately")
        report["queue_clear_ms"] = round((clock()-tick)*1000,1)
        until(lambda:not ctrl.job and win.phase=="idle","interrupt playback")
        check(ctrl.player.stream is None, "Playback stream left open after cancellation")
        report["released_on_cancel"] = True
        report["interrupt_ms"] = round((clock()-tick)*1000)
        check(not ctrl.player.buffer and len(sends)==1, "Audio or send escaped cancellation")
        report["timing_pass"] = bool(0 < measured <= 1500)
        report["ok"] = True
    finally:
        audio.sd.InputStream = original_input
        for device_stream in active:
            device_stream.stopped.set()
        win.close()
        app.processEvents()
