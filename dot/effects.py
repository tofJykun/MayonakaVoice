"""Bounded, in-memory post-processing. Preserve duration for independent pitch and formant control."""
from __future__ import annotations

import math
import warnings
import numpy as np

PRESETS = {
    "custom": (0., 1., 1.),
    "deep": (-3., .90, .96),
    "bright": (2., 1.09, 1.08),
    "tiny": (4.5, 1.18, 1.1),
    "broadcast": (-1.4, .96, .96),
    "phone": (0., 1., 1.),
    "robot": (-.5, .99, .14),
    "echo": (0., 1., 1.),
}


def _tune(x, rate, steps, ratio, span, *, reference_hz=None):
    if len(x) < .11 * rate or (not reference_hz and abs(steps) < .01 and abs(ratio-1) < .001 and abs(span-1) < .001):
        return x
    import parselmouth as pm
    from parselmouth.praat import call
    sound = pm.Sound(x, sampling_frequency=rate)
    track = sound.to_pitch_ac(time_step=.01, pitch_floor=65., pitch_ceiling=660.,
                              voicing_threshold=.53, silence_threshold=.035)
    voiced = track.selected_array["frequency"]
    voiced = voiced[voiced > 0]
    if len(voiced) < 4:
        return x
    median = float(np.median(voiced))
    if reference_hz:
        # Preserve some variation between phrases and avoid octave errors in
        # short references. The converter itself copies the source pitch.
        steps = min(5., max(-5., 8.4*math.log2(reference_hz/median)))
        if abs(steps) < .65:
            return x
    target = min(640., max(62., median * 2**(steps/12.)))
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", pm.PraatWarning)
            result = call([sound, track], "Change gender", ratio, target, span, 1.)
        y = result.values[0].astype(np.float32)
    except (pm.PraatError, ValueError, RuntimeError):
        return x  # Very short or unvoiced pieces have no sensible pitch contour.
    if len(y) < len(x)*.96 or len(y) > len(x)*1.04 or not np.isfinite(y).all():
        return x
    return y


def match_pitch(x, rate, reference_hz):
    if not reference_hz or not 85 <= reference_hz <= 445:
        return x
    y = _tune(x, rate, 0., 1., 1., reference_hz=reference_hz)
    if not len(y):
        return y
    peak = float(np.max(np.abs(y)))
    if not np.isfinite(peak) or peak < 1e-5:
        return x
    return y * (.94 / peak) if peak > .94 else y


def _lilt(x, rate, semitones):
    if abs(semitones) < .01 or len(x) < rate * .14:
        return x
    # Apply a short continuous rising/falling inflection only at the end of a sentence.
    n = min(round(rate * .29), len(x)//2)
    pos = np.arange(n)
    curve = np.linspace(0., 1., n)**1.65
    read = np.cumsum(np.exp2(curve * semitones / 12.)) - 1.
    tail = np.interp(read[read < n], pos, x[-n:]).astype(np.float32)
    return np.concatenate((x[:-n], tail))


def _filter(x, rate, lo, hi):
    # Real, symmetric transfer function keeps filter delay out of the response time.
    f = np.fft.rfftfreq(len(x), 1./rate)
    b = (f*f / (f*f + lo*lo)) / (1. + (f/hi)**6)
    return np.fft.irfft(np.fft.rfft(x) * b, n=len(x)).astype(np.float32)


def _boundary(samples, rate, target_ms):
    """Top up a requested boundary after accounting for the existing quiet tail."""
    if not target_ms or not len(samples):
        return samples
    length = max(0, min(200, int(target_ms))*rate//1000)
    if not length:
        return samples
    tail = samples[-length:]
    active = np.flatnonzero(np.abs(tail)>.003)
    quiet = len(tail) - int(active[-1])-1 if len(active) else len(tail)
    return np.pad(samples, (0,length-quiet)) if quiet<length else samples


def apply(samples, rate, cfg, delivery, final, *, pause=True):
    mode = cfg.effect if cfg.changer else "custom"
    steps, ratio, span = PRESETS.get(mode, PRESETS["custom"])
    if cfg.changer:
        steps += cfg.pitch
        ratio *= cfg.formant/100.
    steps = min(9., max(-9., steps + delivery.pitch))
    ratio = max(.75, min(1.32, ratio))
    span *= delivery.span
    boundary = getattr(delivery,"boundary_ms",0) if pause and not final else 0
    if (not cfg.changer and delivery.name == "neutral") or not len(samples):
        return _boundary(samples,rate,boundary)
    x = np.asarray(samples, dtype=np.float32)
    y = _tune(x, rate, steps, ratio, span)
    if final and delivery.end_pitch:
        y = _lilt(y, rate, delivery.end_pitch)
    if mode == "broadcast":
        y = np.tanh(_filter(y, rate, 82, 6300)*1.8) * .88
    elif mode == "phone":
        y = np.tanh(_filter(y, rate, 480, 2850)*2.3) * .84
    elif mode == "robot":
        t = np.arange(len(y), dtype=np.float32) * (2*math.pi*56./rate)
        y = y * (.68 + .52*np.sin(t))
    elif mode == "echo":
        offset = round(rate * .112)
        dry = y
        y = np.pad(dry, (0, 2*offset))
        y[offset:offset+len(dry)] += .27*dry
        y[2*offset:] += .11*dry
    peak = float(np.max(np.abs(y)))
    if not np.isfinite(peak) or peak < 1e-5:
        return x
    y = y * min(delivery.gain, .96 / peak)
    n = min(int(rate * .004), len(y)//2)
    if n:
        y[:n] *= np.linspace(0., 1., n)
        y[-n:] *= np.linspace(1., 0., n)
    if pause and final and delivery.pause_ms:
        y = np.pad(y, (0, int(rate * delivery.pause_ms / 1000)))
    return np.ascontiguousarray(_boundary(y,rate,boundary), dtype=np.float32)
