"""Offline readers for Japanese, Korean and short Mandarin voice conversions."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import json
import sys

import numpy as np

from .settings import TTS_HOME

PLUS = TTS_HOME / "piper-plus"
KOREAN = TTS_HOME / "mms-kor"
LAURA = TTS_HOME / "laura"


def plugin(*names):
    for name in names:
        path = str(TTS_HOME / "phonetics" / name)
        if path not in sys.path:
            sys.path.append(path)


@lru_cache(maxsize=1)
def _romanizer():
    plugin("korean")
    from uroman import Uroman
    return Uroman()


class Laura:
    def __init__(self):
        from .ort import Session
        cfg = json.loads((LAURA / "config.json").read_bytes())
        self.vocab = cfg["phoneme_id_map"]
        self.rate = cfg["audio"]["sample_rate"]
        self.session = Session(LAURA / "model.onnx", gpu=False)

    def generate(self, text, speed, speaker=0):
        from .hangul import token_ids
        ids = token_ids(text, self.vocab, TTS_HOME)
        args = {"input": np.array([ids], np.int64), "input_lengths": np.array([len(ids)], np.int64),
                "scales": np.array([.5, 1.08 / speed, .6], np.float32)}
        return self.session.run(None, args)[0].reshape(-1), self.rate


class Korean:
    def __init__(self):
        from .ort import Session
        self.vocab = json.loads((KOREAN / "vocab.json").read_bytes())
        self.session = Session(KOREAN / "model.onnx", gpu=False)
        self.romanizer = _romanizer()

    def generate(self, text, speed, speaker=0):
        roman = self.romanizer.romanize_string(text, lcode="kor").lower()
        phones = [self.vocab[char] for char in roman if char in self.vocab]
        if not phones:
            raise ValueError("No Korean phonemes")
        ids = np.zeros((1, 2*len(phones)+1), dtype=np.int64)
        ids[0, 1::2] = phones
        audio = self.session.run(None, {"input_ids": ids, "attention_mask": np.ones_like(ids)})[0].reshape(-1)
        factor = max(.78, min(1.38, speed / 1.08))
        if abs(factor - 1.) > .01:
            import parselmouth as pm
            audio = pm.Sound(audio, sampling_frequency=16000).lengthen(70., 470., 1./factor).values[0]
        return np.asarray(audio, dtype=np.float32), 16000


def reference(samples, rate, encoder):
    """Kaldi 80-bin log mel features, no dither. Only used at installation."""
    import soxr
    plugin("fbank")
    import kaldi_native_fbank as knf
    cfg = knf.FbankOptions()
    cfg.frame_opts.frame_length_ms = 25
    cfg.frame_opts.frame_shift_ms = 10
    cfg.frame_opts.samp_freq = 16000
    cfg.frame_opts.dither = 0
    cfg.mel_opts.num_bins = 80
    extractor = knf.OnlineFbank(cfg)
    x = soxr.resample(samples, rate, 16000, quality="HQ")
    extractor.accept_waveform(16000, x.tolist())
    extractor.input_finished()
    feats = np.stack([extractor.get_frame(i) for i in range(extractor.num_frames_ready)])
    feats -= feats.mean(axis=0, keepdims=True)
    z = encoder.run(None, {"input": feats[None].astype(np.float32)})[0].reshape(1, -1)
    length = np.linalg.norm(z)
    if z.shape != (1, 192) or not np.isfinite(length) or length <= 0:
        raise ValueError("Invalid CAM++ reference")
    return z / length


@lru_cache(maxsize=4)
def _frontend(lang):
    plugin("", "openjtalk", "jpdeps")
    if lang == "zh":
        from .paths import ASR_HOME
        path = str(ASR_HOME / "wake")
        if path not in sys.path:
            sys.path.append(path)
    from piper_plus_g2p import get_phonemizer
    from piper_plus_g2p.encode import PiperEncoder
    table = json.loads((PLUS / "base.onnx.json").read_bytes())["phoneme_id_map"]
    return get_phonemizer(lang), PiperEncoder(table, strict=True)


class PiperPlus:
    def __init__(self):
        from .ort import Session
        self.session = Session(PLUS / "base.onnx", gpu=False)
        self.config = json.loads((PLUS / "base.onnx.json").read_bytes())

    def generate(self, text, speed, speaker=0, lang="ja"):
        g2p, encoder = _frontend(lang)
        tokens, accents = g2p.phonemize_with_prosody(text)
        pairs = [(t, f) for t, f in zip(tokens, accents) if not t.isspace() and t not in ",.;:!¡¿…—–-«»"]
        if not pairs:
            raise ValueError("No phonemes")
        ids, effects = encoder.encode_with_prosody([t for t, f in pairs], [f for t, f in pairs])
        prosody = np.array([[0, 0, 0] if p is None else [p.a1, p.a2, p.a3] for p in effects], np.int64)
        voice = np.load(PLUS / f"base-{int(speaker)}.npy", allow_pickle=False)
        if voice.shape != (1, 192) or not np.isfinite(voice).all() or abs(np.linalg.norm(voice)-1.) > .001:
            raise ValueError("Invalid Piper Plus embedding")
        # Lower the Mandarin source's duration and timbre noise before conversion.
        # Keep the other languages' original prosody settings.
        scales = [.23, 1.16 / speed, .23] if lang == "zh" else [.5, 1.08 / speed, .55]
        args = {"input": np.asarray([ids], np.int64), "input_lengths": np.asarray([len(ids)], np.int64),
                "scales": np.asarray(scales, np.float32), "speaker_embedding": voice,
                "lid": np.asarray([self.config["language_id_map"][lang]], np.int64),
                "prosody_features": prosody[None]}
        wave = self.session.run(None, args)[0].reshape(-1)
        return wave, self.config["audio"]["sample_rate"]
