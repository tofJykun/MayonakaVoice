"""Make tiny OpenVoice reference vectors from installed synthesizers. Never records the user."""
from __future__ import annotations

from argparse import ArgumentParser
import hashlib
import json
from pathlib import Path
import sys
from time import perf_counter

import numpy as np
import parselmouth
import soxr

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dot.engines import Recognizer, Synthesizer, TTS_HOME
from dot.library import CUES, EXTRA, extras, native_language, profile_id
from dot.settings import SPEAKERS
from dot.ort import Session
from dot.tone import extract, spectrogram
from tools.check_clarity import clean, edit

OUT = TTS_HOME / "openvoice"
INDEX = OUT / "profiles.json"


def assess(key, tts, rec, model):
    lang = native_language(key)
    cue = CUES[lang]
    if lang == "zh":
        cue = "大家好，今天天气很好。我们可以开始工作了。"
    start = perf_counter()
    x, rate = tts.speak(cue, key, 1., lang=lang)
    duration = len(x) / rate
    ms = round(1000 * (perf_counter() - start))
    rhythm = parselmouth.Sound(x, sampling_frequency=rate).to_pitch_ac(
        time_step=.012, pitch_floor=67., pitch_ceiling=650.)
    values = rhythm.selected_array["frequency"]
    voiced = values[values > 0]
    f0 = round(float(np.median(voiced))) if len(voiced) else 0
    profile = extract(model, spectrogram(x, rate))
    if not np.isfinite(profile).all() or profile.shape != (1, 256, 1):
        raise ValueError("Non-finite tone embedding")
    cer = None
    if lang in ("en", "zh", "yue"):
        heard = rec.decode(soxr.resample(x, rate, 16000, quality="HQ")).text
        cer = round(edit(clean(cue), clean(heard)) / len(clean(cue)), 4)
    usable = (1.1 <= duration <= 14. and 75 <= f0 <= 540 and (cer is None or cer <= .30))
    name = profile_id(key)
    dest = OUT / (name + ".npy")
    temp = OUT / (name + ".part.npy")
    np.save(temp, profile, allow_pickle=False)
    temp.replace(dest)
    return dict(f0=f0, seconds=round(duration, 2), generate_ms=ms, lang=lang, cer=cer, usable=usable,
                sha256=hashlib.sha256(dest.read_bytes()).hexdigest())


def main():
    p = ArgumentParser()
    p.add_argument("--groups", nargs="+", default=list(EXTRA) + ["kokoro", "yue", "melo"])
    p.add_argument("--force", action="store_true")
    p.add_argument("--keys", nargs="+")
    args = p.parse_args()
    speakers = [k for k in extras(TTS_HOME, complete=True) if k.split(":")[0] in EXTRA]
    speakers += [f"kokoro:{n}" for n in range(len(SPEAKERS))] + ["yue:0", "melo:0"]
    targets = args.keys or [k for k in speakers if k.split(":")[0] in args.groups]
    if not all(k in speakers for k in targets):
        raise ValueError("Invalid speaker selection")
    doc = json.loads(INDEX.read_text(encoding="utf-8")) if INDEX.exists() else {}
    enc = Session(OUT / "tone_color_extract_model.onnx", gpu=False)
    synth = Synthesizer()
    rec = Recognizer(threads=3, dual=False)
    failures = []
    for k in targets:
        path = OUT / (profile_id(k) + ".npy")
        if (not args.force and k in doc and path.exists()
                and doc[k]["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()):
            continue
        print("Testing", k, flush=True)
        try:
            result = assess(k, synth, rec, enc)
            print(k, result["f0"], "Hz", result["seconds"], "s, CER", result["cer"], flush=True)
            doc[k] = result
            temp = INDEX.with_suffix(".tmp")
            temp.write_text(json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=2), encoding="utf-8")
            temp.replace(INDEX)
        except Exception as exc:
            failures.append(k)
            print("FAILED", k, str(exc)[:170], flush=True)
    rec.close()
    enc.close()
    print(f"{len(targets)} requested, {len(doc)} installed, {sum(x['usable'] for x in doc.values())} passed",
          failures, flush=True)
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
