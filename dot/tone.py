"""Local OpenVoice tone conversion. The runtime reads only ONNX and numeric embeddings."""
from __future__ import annotations

from pathlib import Path
import re
import numpy as np

RATE = 22050
WINDOW = np.hanning(1025)[:-1].astype(np.float32)


def spectrogram(x, rate):
    """Match the OpenVoice Hann STFT with 1024-sample frames and a 256-sample hop."""
    x = np.asarray(x, dtype=np.float32).reshape(-1)
    if rate != RATE:
        import soxr
        x = soxr.resample(x, rate, RATE, quality="HQ")
    if len(x) < 1024 or not np.isfinite(x).all():
        raise ValueError("Invalid OpenVoice input")
    frames = np.lib.stride_tricks.sliding_window_view(np.pad(x, 384, mode="reflect"), 1024)[::256]
    stft = np.fft.rfft(frames * WINDOW, axis=-1)
    return np.sqrt(np.abs(stft)**2 + 1e-6).astype(np.float32)[None]


def extract(session, spec):
    return session.run(None, {"input": np.ascontiguousarray(spec)})[0].reshape(1, 256, 1)


def embedding(path):
    vector = np.load(path, allow_pickle=False)
    if vector.shape != (1, 256, 1) or vector.dtype != np.float32 or not np.isfinite(vector).all():
        raise ValueError("Invalid OpenVoice embedding")
    return vector


class ToneConverter:
    engine = "openvoice"

    def __init__(self, root: Path, *, gpu=True):
        from .ort import Session
        self.root = root
        self.provider = "CUDAExecutionProvider" if gpu else "CPUExecutionProvider"
        self.encoder = Session(root / "tone_color_extract_model.onnx", gpu=gpu)
        self.model = Session(root / "portable.onnx", gpu=gpu)
        self.name = None

    def load(self, name, pack=None):
        fingerprint = pack.fingerprint if pack else None
        if name == self.name and fingerprint == getattr(self, "_fingerprint", None):
            return
        if not re.fullmatch(r"[a-z0-9_-]{1,80}", name):
            raise ValueError("Invalid tone ID")
        self.target = pack.vector() if pack else embedding(self.root / f"{name}.npy")
        self._fingerprint = fingerprint
        self.name = name

    def close(self):
        self.encoder.close()
        self.model.close()

    def convert(self, y, rate):
        spec = spectrogram(y, rate)
        params = {"audio": np.ascontiguousarray(spec.transpose(0, 2, 1)),
                  "audio_length": np.asarray([spec.shape[1]], dtype=np.int64),
                  "src_tone": extract(self.encoder, spec), "dest_tone": self.target,
                  "tau": np.array([.3], np.float32)}
        out = self.model.run(None, params)[0].reshape(-1)
        return out, RATE
