"""Speech-to-speech RVC v2. Local ONNX weights only; never load pickle in the application."""
from __future__ import annotations

import json
from pathlib import Path
import re

import numpy as np
import parselmouth
import soxr

from .ort import Session
from .runtime import conversion_threads
from . import voicepack

SEMITONES = {"tianyi": 1.5, "miku": 3.0, "miku_soft": 2.0, "mambo": 3.0, "teto": 2.0}


def pitches(samples, n, semitones, *, floor=82.):
    signal = parselmouth.Sound(samples, sampling_frequency=16000)
    track = signal.to_pitch_ac(time_step=.010, pitch_floor=floor, pitch_ceiling=700.,
                               voicing_threshold=.53, silence_threshold=.035)
    contour = track.selected_array["frequency"]
    offsets = np.rint((np.arange(n) * .01 - track.x1) / track.dx).astype(np.int32)
    hz = contour[np.clip(offsets, 0, len(contour) - 1)] * (2.0 ** (semitones / 12.0))
    hz[(offsets < 0) | (offsets >= len(contour))] = 0.
    mel = 1127.0 * np.log1p(hz / 700.0)
    low, high = 1127 * np.log1p(np.asarray([50., 1100.]) / 700.)
    bins = np.rint(np.clip((mel - low) * 254 / (high - low) + 1, 1, 255))
    return bins[None].astype(np.int64), hz[None].astype(np.float32)


class Converter:
    engine = "rvc"

    def __init__(self, root: Path, *, gpu=True):
        self.root = root
        self.gpu = gpu
        self.provider = "CUDAExecutionProvider" if gpu else "CPUExecutionProvider"
        self.encoder = Session(root / "contentvec.onnx", gpu=gpu, threads=conversion_threads(gpu))
        self.model = None
        self.name = None
        self.rng = np.random.default_rng()

    def load(self, name):
        if not re.fullmatch(r"[a-z0-9_-]{1,64}", name):
            raise ValueError("Invalid voice ID")
        pack = voicepack.get(self.root.parent, "rvc:" + name)
        fingerprint = pack.fingerprint if pack else None
        if self.name == name and fingerprint == getattr(self, "_fingerprint", None):
            return
        meta = pack.meta if pack else json.loads((self.root / (name + ".json")).read_text(encoding="utf-8"))
        sr = meta["sample_rate"]
        version = meta.get("rvc_version", "v2") if pack else meta.get("version")
        if sr not in (32000, 40000, 48000) or version != "v2":
            raise ValueError("Unsupported RVC voice")
        if self.model:
            self.model.close()
            self.model = self.name = None
        self.model = Session(pack.verify() if pack else self.root / (name + ".onnx"),
                             gpu=self.gpu, threads=conversion_threads(self.gpu))
        self._fingerprint = fingerprint
        self.rate, self.sid, self.name = sr, meta.get("speaker", 0), name
        self.shift = float(meta.get("semitones", SEMITONES.get(name, 0)))

    def close(self):
        if self.model:
            self.model.close()
        self.encoder.close()
        self.model = self.name = None

    def convert(self, y, rate):
        audio = soxr.resample(y, rate, 16000, quality="HQ")
        pad = 160 * 12
        x = np.pad(audio, (pad, pad), mode="reflect")
        x = (x - x.mean()) / np.sqrt(x.var() + 1e-7)
        features = self.encoder.run(None, {"audio": x[None].astype(np.float32)})[0]
        features = np.repeat(features, 2, axis=1)
        n = min(len(x) // 160, features.shape[1])
        pitch, f0 = pitches(x, n, self.shift)
        params = {"phone": features[:, :n, :], "phone_lengths": np.array([n], np.int64),
                  "pitch": pitch, "pitchf": f0, "ds": np.array([self.sid], np.int64),
                  "rnd": self.rng.standard_normal((1, 192, n), dtype=np.float32) * 0.66}
        out = self.model.run(None, params)[0].reshape(-1)
        start = int(self.rate * pad / 16000)
        return out[start:start + round(len(y) * self.rate / rate)], self.rate


class SoftVC:
    """HuBERT-Soft units at 50 Hz, pitch at 100 Hz, SoVITS 3.0 decoder at 32 kHz."""
    engine = "sovits"

    def __init__(self, root: Path, *, gpu=True):
        self.root = root
        self.gpu = gpu
        self.provider = "CUDAExecutionProvider" if gpu else "CPUExecutionProvider"
        self.encoder = Session(root / "hubert.onnx", gpu=gpu, threads=conversion_threads(gpu))
        self.model = None
        self.name = None
        self.shift = 1.5

    def load(self, name):
        if name != "milky_green":
            raise ValueError("Unknown SoVITS 3.0 voice")
        pack = voicepack.get(self.root.parent, "sovits:" + name)
        fingerprint = pack.fingerprint if pack else None
        if self.model is None or fingerprint != getattr(self, "_fingerprint", None):
            if self.model:
                self.model.close()
                self.model = None
            self.model = Session(pack.verify() if pack else self.root / (name + ".onnx"),
                                 gpu=self.gpu, threads=conversion_threads(self.gpu))
            self._fingerprint = fingerprint
            self.name = name

    def close(self):
        if self.model:
            self.model.close()
        self.encoder.close()
        self.model = self.name = None

    def convert(self, y, rate):
        audio = soxr.resample(y, rate, 16000, quality="HQ")
        pad = 160 * 12
        x = np.pad(audio, (pad, pad + (-len(audio) % 320)), mode="reflect")
        units = self.encoder.run(None, {"source": x[None, None].astype(np.float32)})[0]
        units = np.repeat(units, 2, axis=1)
        n = units.shape[1]
        _, f0 = pitches(x, n, self.shift)
        params = {"units": units, "lengths": np.array([n], np.int64), "f0": f0, "sid": np.array([0], np.int64)}
        out = self.model.run(None, params)[0].reshape(-1)
        return out[2*pad:2*pad + round(len(y) * 32000 / rate)], 32000
