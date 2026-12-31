"""One shared input stream per explicit hands-free conversation, including in the background."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import threading
from time import perf_counter as clock


@dataclass(frozen=True)
class Heard:
    text: str
    language: str
    sound: float
    asr_ms: int
    accepted: float


class Conversation:
    LIMIT = 3
    LIFETIME = 45.
    TAIL = .18

    def __init__(self, controller, job):
        self.ctrl = controller
        self.turn = job
        self.lock = threading.RLock()
        self.cancel = threading.Event()
        self.released = threading.Event()
        self.pending = deque()
        self.busy = False
        self.pauses = set()
        self.epoch = 1
        self.resume_at = 0.
        self.capture_error = ""
        self.end_result = ""
        self.worker = None
        self.reader = None

    def accepting(self):
        # Only a generation number crosses into the real-time stream callback.
        # A short pause that ends before the next callback must still invalidate
        # the partial sentence and all buffers from the previous generation.
        if self.cancel.is_set() or self.pauses or clock() < self.resume_at:
            return 0
        return self.epoch

    def pause(self, why):
        with self.lock:
            self.pauses.add(why)
            self.epoch += 1
            if why == "approval":
                self.clear()

    def resume(self, why):
        with self.lock:
            if why in self.pauses:
                if why == "playback":
                    self.resume_at = clock()+self.TAIL
                self.epoch += 1
                self.pauses.remove(why)

    def clear(self):
        if self.pending:
            self.pending.clear()
            self.ctrl.send_event("queued", 0)

    def start(self):
        from .controller import Worker
        self.worker = Worker("dot-microphone", self._failed)
        self.worker.post(self._read)
        self.worker.finish()

    def _fresh_reader(self):
        from .controller import Interaction
        from .wake import WakeGate
        cfg = self.turn.settings
        self.reader = Interaction(cfg, "listen", stop=self.cancel)
        if not cfg.proactive:
            self.reader.gate = WakeGate.from_settings(cfg)

    def _read(self):
        from .audio import AppSilenceTimeout, Microphone
        try:
            if self.cancel.is_set():
                return
            cfg = self.turn.settings
            mic = Microphone(cfg.mic, cfg.endpoint_ms, cfg.silence_ms == 0)
            mic.cancelled = self.cancel
            self._fresh_reader()
            mic.capture(
                on_open=lambda _: self.ctrl.send_event("phase", "listening"),
                on_utterance=self._screen,
                on_candidate=lambda x: self.ctrl._predict(self.reader, x),
                on_voice=(lambda x: self.ctrl._predict_voice(self.reader, x)) if cfg.speaker_filter else None,
                needs_more=(lambda text: self.reader.gate.keep_listening(text)) if not cfg.proactive else None,
                level=lambda v, talk: self.ctrl.send_event("level", (v, talk)) if not self.busy else None,
                accepting=self.accepting,
                on_reset=self._fresh_reader,
                app_wait_seconds=cfg.app_wait_seconds,
                waiting=lambda: not self.busy,
            )
            if not self.cancel.is_set():
                self._failed(RuntimeError("声音输入意外停止。 / Audio input ended unexpectedly."))
        except AppSilenceTimeout:
            with self.lock:
                if not self.cancel.is_set() and not self.busy:
                    self.end_result = "app_timeout"
        except Exception as exc:
            self._failed(exc)
        finally:
            self.reader = None
            self.released.set()
            with self.lock:
                if not self.busy:
                    self._end(self.end_result or ("error" if self.capture_error else "cancel"))

    def _failed(self, error):
        with self.lock:
            if self.cancel.is_set():
                return
            self.capture_error = str(error)
            self.cancel.set()
            self.clear()
            if self.busy:
                self.ctrl.send_event("listen_fault", self.capture_error)

    def _screen(self, cap):
        epoch = self.accepting()
        if not epoch:
            return self.cancel.is_set()
        if cap.overflows:
            self.ctrl.send_event("listen_gap", cap.overflows)
            self._fresh_reader()
            return False  # Never execute a command with gaps.
        reader = self.reader
        status, text = self.ctrl._recognize(reader, cap)
        reader.prediction = None
        with self.lock:
            if self.accepting() != epoch:
                return self.cancel.is_set()
            if status == "send":
                self.submit(Heard(text, reader.language, cap.end_time, reader.asr_ms, clock()))
            elif status == "armed":
                self.ctrl.send_event("armed", reader.settings.wake_seconds)
            elif status == "dismiss":
                self.ctrl.send_event("armed", 0)
            elif status == "profile_error":
                self._failed(RuntimeError("声纹验证失败，已停听。 / Voice check failed. Listening stopped."))
        return self.cancel.is_set()

    def _expire(self, now):
        lost = 0
        while self.pending and now-self.pending[0].accepted > self.LIFETIME:
            self.pending.popleft()
            lost += 1
        if lost:
            self.ctrl.send_event("queue_expired", lost)
            self.ctrl.send_event("queued", len(self.pending))

    def submit(self, heard):
        with self.lock:
            if self.cancel.is_set() or self.ctrl.closing or self.ctrl.job is not self.turn:
                return
            if self.busy:
                self._expire(heard.accepted)
                if len(self.pending) >= self.LIMIT:
                    self.ctrl.send_event("queue_full")
                    return
                self.pending.append(heard)
                self.ctrl.send_event("queued", len(self.pending))
            else:
                self._dispatch(heard)

    def _dispatch(self, heard):
        job = self.turn
        self.busy = True
        # Re-evaluate this per turn. Memory pressure can clear during a long
        # conversation without requiring the user to reopen the microphone.
        # An unavailable main voice is not a reason to mute a whole turn.
        # The speech worker retries it and can provide a local system voice.
        job.settings.auto_speak = self.ctrl.settings.auto_speak and self.ctrl._deferred != "all"
        job.language = heard.language
        job.asr_ms, job.last_sound = heard.asr_ms, heard.sound
        job.accepted = heard.accepted
        job.dispatched = clock()
        self.ctrl._dispatch_voice(job, heard.text)

    def finished(self, job, result):
        with self.lock:
            if self.turn is not job:
                return
            self.busy = False
            if result not in ("ok", "no_answer") or self.cancel.is_set() or self.ctrl.closing:
                self.cancel.set()
                self.clear()
                self._end("error" if self.capture_error and result == "ok" else result)
                return
            # There is never a moment when the session can be switched between
            # two linked turns. Only the network worker starts a second request.
            from .controller import Interaction
            self.ctrl.serial += 1
            self.turn = Interaction(job.settings, "listen", serial=self.ctrl.serial, conversation=self)
            self.ctrl.job = self.turn
            self.ctrl.send_event("listen_cycle", result)
            self._expire(clock())
            if self.pending:
                heard = self.pending.popleft()
                self.ctrl.send_event("queued", len(self.pending))
                self._dispatch(heard)
            else:
                self.ctrl.send_event("phase", "listening")

    def _end(self, result):
        if self.ctrl.job is not self.turn:
            return
        self.cancel.set()
        self.clear()
        if not self.released.is_set():
            self.end_result = result
            return
        self.turn.error = self.turn.error or self.capture_error
        self.turn.conversation = None
        if self.ctrl._handsfree is self:
            self.ctrl._handsfree = None
        self.ctrl._finish_once(self.turn, result)

    def stop(self):
        with self.lock:
            self.cancel.set()
            self.clear()
            self.turn.stop.set()
            self.turn.final_ready.set()
            if self.released.is_set() and not self.busy:
                self._end("cancel")
            return self.busy
