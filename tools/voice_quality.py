"""Offline voice quality checks. These never authorize or identify an individual.

The release gate is deliberately conservative. Scores from independent evaluators
are evidence only. No file, metadata flag or metric upgrades a voice in the app.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import math
from pathlib import Path
import unicodedata

import numpy as np
import soxr

from dot.reference import decode_pcm
from tools.check_clarity import clean, edit

RATE = 16000
MIN_FIT_SECONDS = 180
MIN_HOLDOUT_SECONDS = 300
MIN_HOLDOUT_CLIPS = 30
MIN_LISTENERS = 5


def unit(x):
    x = np.asarray(x, dtype=np.float64)
    norm = np.linalg.norm(x, axis=-1, keepdims=True)
    if not np.isfinite(norm).all() or np.any(norm < 1.e-8):
        raise ValueError("Non-finite or empty embedding")
    return x / norm


def digest_pcm(x):
    """Trim edge padding; normalize fixed-rate, mono PCM independently of the WAV container."""
    x = np.asarray(x, np.float32)
    if x.ndim != 1 or not len(x) or not np.isfinite(x).all() or abs(x).max() < .001:
        raise ValueError("Invalid audio")
    x = x / abs(x).max()
    nz = np.flatnonzero(abs(x) >= .01)
    values = np.round(x[nz[0]:nz[-1]+1] * 16383).astype("<i2")
    return sha256(values.tobytes()).hexdigest()


def speech_quality(x, sr):
    """Fail fast on damaged audio. Music, other people and reverb also require human review."""
    x = np.asarray(x, dtype=np.float32)
    if not 16000 <= sr <= 192000 or not 3 <= len(x)/sr <= 20:
        raise ValueError("Use a 3–20 s clip, at least 16 kHz")
    if x.ndim != 1 or not np.isfinite(x).all():
        raise ValueError("Expected finite mono audio")
    if np.mean(np.abs(x) >= .999) > .0001 or np.max(abs(x)) > 1.:
        raise ValueError("Clipped recording")
    if abs(x.mean()) > .015:
        raise ValueError("Large DC offset")
    x = x - x.mean()
    if np.max(abs(x)) < .03:
        raise ValueError("Very low level")
    frames = sr // 50
    windows = x[:len(x)//frames*frames].reshape(-1, frames)
    rms = np.sqrt(np.mean(windows**2, axis=1))
    ref = np.percentile(rms, 90)
    floor = np.percentile(rms, 5)
    active = rms >= max(.001, ref*.06)
    if ref < .008 or np.mean(active) < .50:
        raise ValueError("Insufficient speech or too much silence")
    contrast_db = 20 * math.log10(ref/max(floor, 1e-6))
    if contrast_db < 16:
        raise ValueError("Low level contrast. Check noise and compression")
    return dict(seconds=len(x)/sr, active_seconds=float(active.sum())*.02, contrast_db=round(contrast_db, 2))


@dataclass
class Clip:
    path: Path
    text: str
    session: str
    audio_hash: str
    seconds: float
    voiced_seconds: float
    pitch: float
    speaker: np.ndarray
    template: np.ndarray | None = None


def pitch(x, rate):
    import parselmouth
    values = parselmouth.Sound(x, sampling_frequency=rate).to_pitch_ac(
        time_step=.012, pitch_floor=65, pitch_ceiling=640).selected_array["frequency"]
    valid = values[values > 0]
    if len(valid) < 28:
        raise ValueError("Insufficient voiced speech")
    return float(np.median(valid))


def load_clip(path, speaker, encoder=None):
    from dot.tone import extract, spectrogram
    data, sr = decode_pcm(path)
    if data.shape[1] != 1:
        raise ValueError("Use a mono PCM WAV for the evaluation set")
    x = data[:, 0]
    qc = speech_quality(x, sr)
    text = unicodedata.normalize("NFKC", path.with_suffix(".txt").read_text(encoding="utf-8-sig")).strip()
    if not 4 <= len(clean(text)) <= 220 or not text.isprintable():
        raise ValueError("Expected a single, checked transcript line")
    audio = soxr.resample(x, sr, RATE, quality="HQ") if sr != RATE else x
    template = None
    if encoder is not None:
        template = extract(encoder, spectrogram(x * (.85 / max(abs(x))), sr))
    return Clip(path, text, path.parent.name.casefold(), digest_pcm(audio),
                qc["seconds"], qc["active_seconds"], pitch(x, sr), speaker.vector(audio), template)


def read_split(folder, speaker, encoder=None):
    from dot.runtime import require_memory
    if not folder.is_dir():
        raise FileNotFoundError(folder)
    paths = sorted(folder.rglob("*.wav"))
    if not paths or len(paths) > 5000 or any(p.parent.parent != folder for p in paths):
        raise ValueError("Use one subfolder per recording session, with WAV and TXT pairs")
    rows = []
    for path in paths:
        require_memory(128)
        if path.is_symlink() or not path.resolve().is_relative_to(folder.resolve()):
            raise ValueError("Keep all clips inside the specified dataset")
        try:
            rows.append(load_clip(path, speaker, encoder))
        except Exception as e:
            raise ValueError(f"{path.name}: {e}") from e
    return rows


def independent(train, holdout):
    """Check each split, identical PCM, transcript and named source sessions. No implicit random split."""
    if not train or not holdout:
        raise ValueError("Both splits are required")
    all_clips = train + holdout
    if len({c.audio_hash for c in all_clips}) != len(all_clips):
        raise ValueError("Duplicated audio across the dataset")
    if {c.session for c in train} & {c.session for c in holdout}:
        raise ValueError("A recording session cannot be used in both splits")
    lines = [clean(c.text) for c in all_clips]
    if len(set(lines)) != len(lines):
        raise ValueError("Repeated transcript in the dataset")
    return True


def robust_fit(clips):
    """Fit a robust OpenVoice prototype using only development data. Reject suspect speakers."""
    if len(clips) < 12 or len({c.session for c in clips}) < 2 or sum(c.voiced_seconds for c in clips) < MIN_FIT_SECONDS:
        raise ValueError("Need two sessions, 12 clips and 180 active seconds to fit a candidate")
    if len({c.audio_hash for c in clips}) != len(clips) or len({clean(c.text) for c in clips}) != len(clips):
        raise ValueError("Duplicate recording or transcript")
    sv = unit(np.stack([c.speaker for c in clips]))
    center = unit(np.median(sv, axis=0))
    scores = sv @ center
    med = np.median(scores)
    mad = np.median(abs(scores-med))
    rejected = np.flatnonzero(scores < max(.53, med-max(.13, 4.5*mad)))
    if len(rejected):
        raise ValueError("Review possible speaker or recording changes: " +
                         ", ".join(clips[i].path.name for i in rejected[:12]))
    # Weiszfeld iterations on unnormalized OpenVoice vectors preserve decoder
    # scale. Equal total weight per recording session limits channel bias.
    raw = np.stack([c.template.reshape(-1) for c in clips]).astype(np.float64)
    if raw.shape[1] != 256 or not np.isfinite(raw).all():
        raise ValueError("Bad tone vectors")
    sessions = [c.session for c in clips]
    session_counts = {s: sessions.count(s) for s in set(sessions)}
    weights = np.asarray([1/session_counts[s] for s in sessions])
    proto = np.average(raw, axis=0, weights=weights)
    for _ in range(50):
        distance = np.linalg.norm(raw-proto, axis=1)
        new = np.average(raw, axis=0, weights=weights/np.maximum(1e-6, distance))
        if np.linalg.norm(new-proto) < 1e-6:
            proto = new
            break
        proto = new
    return proto.astype("<f4").reshape(1,256,1), round(float(np.median([c.pitch for c in clips])))


def aggregate_errors(expected, recognized):
    if len(expected) != len(recognized) or not expected:
        raise ValueError("Missing recognition result")
    scores = [(edit(clean(a), clean(b)), len(clean(a))) for a, b in zip(expected, recognized)]
    if any(length == 0 for _, length in scores):
        raise ValueError("Empty target transcript")
    return sum(i for i, _ in scores)/sum(n for _, n in scores), max(i/n for i, n in scores)


def machine_gate(holdout, generated, negatives, reference_decodes, decodes, lang):
    """Compare same-text held-out recordings to speech from a fixed candidate."""
    if lang not in ("zh", "en", "ja", "ko", "yue"):
        raise ValueError("This evaluation requires a supported independent ASR")
    if not generated or len(generated) != len(holdout) or len(holdout) < 2:
        raise ValueError("Unpaired results")
    refs = unit(np.stack([c.speaker for c in holdout]))
    synth = unit(np.stack([c.speaker for c in generated]))
    # Compare each sample with the other recording sessions, never its own matching sentence.
    different = np.not_equal.outer([c.session for c in holdout], [c.session for c in holdout])
    if not different.any(axis=1).all():
        raise ValueError("Holdout needs at least two separate recording sessions")
    target = unit(different.astype(float) @ refs)
    baseline = (refs * target).sum(1)
    scores = (synth * target).sum(1)
    threshold = max(.65, float(np.quantile(baseline, .10)) - .04)
    margin = scores - (synth @ unit(np.stack(negatives)).T).max(axis=1)
    truth = [c.text for c in holdout]
    base_cer, _ = aggregate_errors(truth, reference_decodes)
    cer, worst = aggregate_errors(truth, decodes)
    f0_error = np.abs(12*np.log2(np.array([g.pitch for g in generated]) /
                                 np.array([r.pitch for r in holdout])))
    durations = [g.seconds/r.seconds for g,r in zip(generated,holdout)]
    metrics = dict(language=lang, clips=len(holdout), seconds=sum(c.seconds for c in holdout),
                   active_seconds=sum(c.voiced_seconds for c in holdout), reference_cosine_p10=np.quantile(baseline,.1),
                   minimum_target=threshold, similarity_p10=np.quantile(scores,.1), similarity_median=np.median(scores),
                   min_other_speaker_margin=margin.min(), ref_cer=base_cer, cer=cer, worst_cer=worst,
                   pitch_median_st= np.median(f0_error), pitch_p90_st=np.quantile(f0_error,.9))
    checks = dict(coverage=len(holdout) >= MIN_HOLDOUT_CLIPS and metrics["active_seconds"] >= MIN_HOLDOUT_SECONDS,
                  calibration=metrics["reference_cosine_p10"] >= .65,
                  similarity=metrics["similarity_p10"] >= threshold and scores.min() >= threshold-.07,
                  separation=len(negatives) >= 3 and margin.min() >= .15,
                  intelligibility=base_cer <= .05 and cer <= .03 and cer <= base_cer+.015 and worst <= .15,
                  pitch=metrics["pitch_median_st"] <= 1.5 and metrics["pitch_p90_st"] <= 3,
                  timing=all(.60 <= ratio <= 1.55 for ratio in durations),
                  unique_audio=len(set(c.audio_hash for c in generated+holdout)) == 2*len(holdout),
                  language_coverage=all(clean(v) for v in decodes))
    return dict(metrics={k: round(float(v),5) if k not in ("clips","language") else v for k,v in metrics.items()},
                checks={k: bool(v) for k, v in checks.items()}, machine_pass=all(checks.values()))


def listening_gate(ratings, case_ids):
    """Require complete, non-duplicated blind listeners and ratings tied to this specific suite."""
    if len(set(case_ids)) < MIN_HOLDOUT_CLIPS or len(set(case_ids)) != len(case_ids):
        return False
    seen = {}
    for entry in ratings:
        who, case = entry.get("listener"), entry.get("case")
        if not isinstance(who, str) or not who.strip() or case not in case_ids:
            return False
        who = who.casefold().strip()
        rows = seen.setdefault(who, {})
        values = [entry.get(k) for k in ("similarity", "naturalness", "intelligibility")]
        if case in rows or entry.get("artifact") is not False:
            return False
        if any(type(n) is not int or not 1 <= n <= 5 for n in values):
            return False
        rows[case] = values
    if len(seen) < MIN_LISTENERS or not all(set(rows) == set(case_ids) for rows in seen.values()):
        return False
    scores = np.array([[r[case] for case in case_ids] for r in seen.values()])
    return bool((scores.mean(axis=(0,1)) >= [4.5,4.3,4.6]).all() and
                (scores.mean(axis=0) >= 4.).all() and (scores >= 3).all())
