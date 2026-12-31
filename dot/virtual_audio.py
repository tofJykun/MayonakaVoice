"""Simulation for packaged checks. Never imports PortAudio or opens a system device."""
from __future__ import annotations

from types import SimpleNamespace
import threading
import time
import numpy as np

VIRTUAL = True
RATE = 48000


class PortAudioError(RuntimeError):
    pass


class _Stream:
    def __init__(self, *, samplerate, channels, callback, **kwargs):
        self.rate, self.channels, self.callback = samplerate, channels, callback
        self.active = False
        self.latency = .022
        self.stop_event = threading.Event()
        self.thread = None

    def start(self):
        if self.active:
            return
        self.stop_event.clear()
        self.active = True
        self.thread = threading.Thread(target=self._pump, name="simulated-audio", daemon=True)
        self.thread.start()

    def _pump(self):
        n = self.rate // 100
        status = SimpleNamespace(output_underflow=False, input_overflow=False)
        when = SimpleNamespace(currentTime=100., inputBufferAdcTime=100.-self.latency-n/self.rate,
                               outputBufferDacTime=100.+self.latency)
        frame = np.zeros((n, self.channels), dtype=np.float32)
        due = time.perf_counter()
        try:
            while not self.stop_event.is_set():
                self.callback(frame, n, when, status)
                due += n / self.rate
                now = time.perf_counter()
                if due < now - .05:
                    due = now
                if self.stop_event.wait(max(0., due-now)):
                    return
        finally:
            self.active = False

    def abort(self, **kwargs):
        self.stop_event.set()
        self.active = False

    def close(self, **kwargs):
        self.abort()
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(1.)


class OutputStream(_Stream):
    pass


class InputStream(_Stream):
    """Silence only, so the exercise can check cancellation before injecting its own frames."""


class WasapiSettings:
    def __init__(self, **kwargs):
        self.options = kwargs
