"""Optional local speaker filter. Never use a voice match to authorize an action."""
from __future__ import annotations
import base64
import ctypes
from dataclasses import dataclass, field
import threading
from time import perf_counter

import numpy as np

MODEL = "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"
RATE = 16000
DIM = 192
MIN_MATCH_S = .65


@dataclass
class Enrollment:
    """One opt-in, six-second local capture. Never sends or writes audio."""
    mic: str
    cancel: threading.Event = field(default_factory=threading.Event)
    done: threading.Event = field(default_factory=threading.Event)
    start: float = 0.
    duration: float = 6.
    profile: str = field(default="", repr=False)
    error: str = ""

    def run(self):
        timer = None
        try:
            if self.cancel.is_set():
                return
            from .audio import Microphone
            mic = Microphone(self.mic)
            mic.cancelled = self.cancel
            timer = threading.Timer(self.duration, mic.released.set)
            timer.daemon = True

            def opened(_):
                self.start = perf_counter()
                timer.start()
            result = mic.capture(manual=True, on_open=opened)
            if self.cancel.is_set():
                return
            if not result or result.overflows:
                self.error = "too_short" if not result else "overflow"
                return
            self.profile = Speaker().enroll(result.samples)
        except Exception as exc:
            self.error = str(exc)
        finally:
            if timer:
                timer.cancel()
            self.done.set()


class _Blob(ctypes.Structure):
    _fields_ = [("length", ctypes.c_uint32), ("data", ctypes.c_void_p)]


def _protect(data: bytes, encrypt: bool):
    """Use current-user Windows DPAPI. Never fall back to writing plaintext."""
    from ctypes import wintypes as wt
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    blob_ptr = ctypes.POINTER(_Blob)
    func = crypt.CryptProtectData if encrypt else crypt.CryptUnprotectData
    func.argtypes = [blob_ptr, wt.LPCWSTR if encrypt else ctypes.POINTER(wt.LPWSTR),
                     blob_ptr, ctypes.c_void_p, ctypes.c_void_p, wt.DWORD, blob_ptr]
    func.restype = wt.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    buf = ctypes.create_string_buffer(data)
    source = _Blob(len(data), ctypes.addressof(buf))
    dest = _Blob()
    if not func(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(dest)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(dest.data, dest.length)
    finally:
        ctypes.memset(dest.data, 0, dest.length)
        kernel.LocalFree(dest.data)


def _unit(vector):
    a = np.asarray(vector, dtype=np.float32)
    if a.shape != (DIM,) or not np.isfinite(a).all() or np.linalg.norm(a) < 1e-6:
        raise ValueError("Invalid speaker profile")
    return a / np.linalg.norm(a)


def seal(vector):
    return base64.b64encode(_protect(_unit(vector).astype("<f4").tobytes(), True)).decode("ascii")


def unseal(encoded):
    raw = _protect(base64.b64decode(encoded, validate=True), False)
    return _unit(np.frombuffer(raw, dtype="<f4"))


class Speaker:
    def __init__(self):
        from .engines import so, ASR_HOME, required
        config = so.SpeakerEmbeddingExtractorConfig(model=required(ASR_HOME/MODEL),num_threads=2)
        self.engine = so.SpeakerEmbeddingExtractor(config)
        if self.engine.dim != DIM:
            raise ValueError("Wrong speaker model")

    def vector(self, audio):
        if len(audio) < int(MIN_MATCH_S * RATE):
            raise ValueError("Speech sample too short")
        stream = self.engine.create_stream()
        stream.accept_waveform(RATE,np.ascontiguousarray(audio,dtype=np.float32))
        stream.input_finished()
        if not self.engine.is_ready(stream):
            raise ValueError("Not enough speech")
        return _unit(self.engine.compute(stream))

    def enroll(self, audio):
        from .engines import detector
        from .signal import DetectionLevel, has_dynamics
        vad = detector(320)
        level = DetectionLevel()
        speech = []
        x = np.pad(audio,(0, RATE))
        for i in range(0,len(x)-511,512):
            vad.accept_waveform(level.apply(x[i:i+512]))
            while not vad.empty():
                segment = vad.front
                start = int(segment.start)
                voice = x[start:start+len(segment.samples)]
                if has_dynamics(voice):
                    speech.append(voice)
                vad.pop()
        if not speech or sum(map(len,speech)) < RATE*2:
            raise ValueError("too_short")
        return seal(self.vector(np.concatenate(speech)))

    def matches(self, audio, profile, threshold):
        if len(audio) < int(MIN_MATCH_S * RATE):
            return False
        # Bound verification time on long manual holds. ASR retains the whole turn.
        return float(self.vector(audio[-8*RATE:]) @ unseal(profile)) >= threshold
