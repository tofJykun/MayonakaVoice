"""Build a portable numeric tone profile from a short, authorized local recording."""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
import wave
import numpy as np

from . import voicepack as vp


def decode_pcm(path):
    """Read raw, bounded PCM. Keep channel levels intact for quality checks."""
    with wave.open(str(path), "rb") as src:
        n, bits, rate, channels = src.getnframes(), src.getsampwidth(), src.getframerate(), src.getnchannels()
        if not (8000 <= rate <= 192000 and 1 <= channels <= 2 and bits in (1, 2, 3, 4)):
            raise ValueError("Use mono or stereo PCM, 8–192 kHz.")
        if not rate * 1.5 <= n <= rate * 60:
            raise ValueError("Use 1.5–60 seconds of speech.")
        data = src.readframes(n)
        if len(data) != n * channels * bits:
            raise ValueError("Incomplete WAV")
    if bits == 3:
        y = np.frombuffer(data, np.uint8).reshape(-1, 3).astype(np.int32)
        y = ((y[:, 0] << 8) | (y[:, 1] << 16) | (y[:, 2] << 24)).astype(np.float32) / 2147483648.
    elif bits == 1:
        y = (np.frombuffer(data, np.uint8).astype(np.float32) - 128.) / 128.
    else:
        y = np.frombuffer(data, "<i" + str(bits)).astype(np.float32) / float(1 << (bits*8-1))
    return y.reshape(-1, channels), rate


def read_pcm(path):
    channels, rate = decode_pcm(path)
    y = channels.mean(1)
    y -= y.mean()
    peak = np.max(np.abs(y))
    if peak < .005:
        raise ValueError("Silent recording")
    y *= .85 / peak
    speech = np.flatnonzero(abs(y) > .04)
    if len(speech) < .07 * rate:
        raise ValueError("Too little speech")
    y = y[max(0, speech[0] - rate//20):speech[-1] + rate//20]
    if len(y) < 1.35 * rate:
        raise ValueError("Too little speech")
    return y[:rate*24], rate


def analyze(samples, rate, home):
    from .tone import spectrogram, extract
    from .ort import Session
    import parselmouth
    encoder = Session(home / "openvoice/tone_color_extract_model.onnx", gpu=False)
    try:
        vector = extract(encoder, spectrogram(samples, rate))
    finally:
        encoder.close()
    pitch = parselmouth.Sound(samples, sampling_frequency=rate).to_pitch_ac(
        time_step=.012, pitch_floor=72., pitch_ceiling=620.).selected_array["frequency"]
    pitch = pitch[pitch > 0]
    if len(pitch) < 18:
        raise ValueError("No clear speaking voice detected")
    return vector, round(float(np.median(pitch)))


def from_wave(path, name, home):
    home = Path(home)
    name = " ".join(name.split())[:60]
    if not name or not name.isprintable():
        raise ValueError("Use a short display name")
    vector, f0 = analyze(*read_pcm(path), home)
    slug = sha256(vector.tobytes() + name.encode("utf-8")).hexdigest()[:16]
    filename = vp.folder(home) / f"custom_{slug}.voma"
    if filename.exists():
        current = vp.read(filename)
        if current.key == "profile:" + slug and np.array_equal(current.vector(), vector):
            return current
        raise FileExistsError(filename)
    return vp.write(filename, dict(id="profile:" + slug, zh=name, en=name, f0=f0, group="custom"), vector=vector)
