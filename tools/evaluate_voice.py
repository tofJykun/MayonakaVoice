"""Run supervised local, language-specific evaluations with no network or physical sound card."""
from __future__ import annotations

from argparse import ArgumentParser
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import sys
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dot.resources import load_numpy

np = load_numpy()
import soxr

from dot import voicepack
from dot.paths import TTS_HOME
from dot.reference import decode_pcm
from tools.fit_voice import CANDIDATES
from tools.voice_quality import (Clip, digest_pcm, independent, listening_gate, machine_gate, pitch, read_split,
                                 MIN_HOLDOUT_CLIPS, MIN_HOLDOUT_SECONDS, RATE)


def measured_audio(audio, rate, path, text, speaker):
    y = np.asarray(audio, dtype=np.float32)
    if (y.ndim != 1 or not np.isfinite(y).all() or abs(y).max(initial=0) < .015
            or np.mean(abs(y) > .999) > .0001 or abs(y).max() > 1 or not 1 <= len(y)/rate <= 34):
        raise ValueError("Rejected silent, nonfinite, clipped or truncated synthesis")
    x = soxr.resample(y, rate, RATE, quality="HQ") if rate != RATE else y
    return (Clip(path, text, "generated", digest_pcm(x), len(y)/rate, 0., pitch(y, rate),
                 speaker.vector(x)), x)


def save_pair(folder, reference, synthesis):
    """Level-match for audition. A/B assignment stays in a private file outside the listening folder."""
    folder.mkdir(parents=True, exist_ok=True)
    pair = [reference, synthesis]
    swap = secrets.randbelow(2)
    target = min(.075, *(float(np.sqrt(np.mean(x*x)))*.92 / float(abs(x).max()) for x in pair))
    for name, array in zip(("A","B"), pair[::-1] if swap else pair):
        values = np.rint(array * (32767*target / float(np.sqrt(np.mean(array*array))))).astype("<i2")
        with wave.open(str(folder / f"{name}.wav"), "wb") as f:
            f.setparams((1, 2, RATE, len(array), "NONE", "none"))
            f.writeframes(values.tobytes())
    return "A" if swap else "B"


def collect_blind_results(folder, path):
    result = json.loads((folder / "metrics.json").read_bytes())
    ratings = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(ratings, list) or any(not isinstance(entry, dict) for entry in ratings):
        raise ValueError("Expected a JSON list of independent listener ratings")
    result["blind_pass"] = listening_gate(ratings, result["cases"])
    result["eligible_for_manual_review"] = result["machine_pass"] and result["blind_pass"]
    # Neither scores nor user supplied metadata can mark a voice verified in the app.
    (folder / "panel-result.json").write_text(json.dumps(result, indent=2)+"\n", encoding="utf-8")
    print("Blind review passed", result["blind_pass"], "Eligible for manual review", result["eligible_for_manual_review"])


def evaluate(dataset, key, lang, create_panel, upstream=False):
    from dot.engines import Recognizer, Synthesizer
    from dot.speaker import Speaker
    from dot.runtime import require_memory
    from dot.library import recipe
    pack = voicepack.get(TTS_HOME, key)
    if not pack or pack.meta["kind"] == "service":
        raise ValueError("Choose an installed, local .voma by ID")
    pack_sum = voicepack.checksum(pack.verify())
    if not recipe(TTS_HOME, key, lang)[1] and recipe(TTS_HOME, key, lang)[0] != key:
        raise ValueError("Playback would use a different speaker")
    require_memory(1000)
    speaker = Speaker()
    holdout = read_split(dataset / "holdout" / lang, speaker)
    if len(holdout) < MIN_HOLDOUT_CLIPS or sum(c.voiced_seconds for c in holdout) < MIN_HOLDOUT_SECONDS:
        raise ValueError("Supply at least 30 clips totaling five active minutes for this language")
    if len({c.session for c in holdout}) < 2:
        raise ValueError("Record at least two independent holdout sessions")
    if upstream:
        if not key.startswith(("rvc:", "sovits:", "niao:")):
            raise ValueError("External-model evaluation is reserved for community or concatenated voices")
        if len({c.audio_hash for c in holdout}) != len(holdout):
            raise ValueError("Duplicate holdout recording")
        from tools.check_clarity import clean
        if len({clean(c.text) for c in holdout}) != len(holdout):
            raise ValueError("Duplicate holdout sentence")
    else:
        train = read_split(dataset / "train", speaker)
        independent(train, holdout)
        # Only a frozen, locally fitted candidate may be evaluated as a local fit.
        provenance = json.loads((CANDIDATES / key.partition(":")[2] / "fit.json").read_bytes())
        digest = sha256("".join(sorted(c.audio_hash for c in train)).encode("ascii")).hexdigest()
        if provenance["sha256"] != pack_sum or digest != provenance["dataset"]:
            raise ValueError("Training set or evaluated candidate differs from its fit record")
    impostors = read_split(dataset / "others" / lang, speaker)
    if len({c.session for c in impostors}) < 3:
        raise ValueError("Use three separate other speakers, one folder for each")
    if len({c.audio_hash for c in impostors+holdout}) != len(impostors+holdout):
        raise ValueError("Other-speaker and reference files must be independent")
    if any(float(a.speaker @ b.speaker) >= .60 for a in impostors for b in holdout):
        raise ValueError("Other-speaker calibration set overlaps too closely with target")
    uid = secrets.token_hex(8)
    folder = CANDIDATES / ("evaluation_" + uid)
    folder.mkdir(parents=True)
    synth = Synthesizer()
    rec = Recognizer(dual=False)
    made, base, heard, cases, answers = [], [], [], [], {}
    try:
        for i, row in enumerate(holdout):
            require_memory(192)
            raw, hz = decode_pcm(row.path)
            original = soxr.resample(raw[:, 0], hz, RATE, quality="HQ") if hz != RATE else raw[:,0]
            if digest_pcm(original) != row.audio_hash:
                raise ValueError("Reference changed during the evaluation")
            ref = rec.decode(original)
            if ref.event.lower() != "speech" or not ref.text or ref.language != lang:
                raise ValueError(f"Review ASR language and non-speech events: {row.path.name}")
            audio, rate = synth.speak(row.text, key, speed=1., lang=lang)
            generated, x = measured_audio(audio, rate, row.path, row.text, speaker)
            hyp = rec.decode(x)
            if hyp.event.lower() != "speech" or hyp.language != lang:
                raise ValueError("Non-speech or language mismatch in synthesis")
            if any(generated.audio_hash == item.audio_hash for item in made):
                raise ValueError("Identical output for different texts")
            case = sha256((uid+pack_sum+row.audio_hash+generated.audio_hash).encode()).hexdigest()[:16]
            if create_panel:
                answers[case] = save_pair(folder / "listening" / case, original, x)
            cases.append(case)
            made.append(generated)
            base.append(ref.text)
            heard.append(hyp.text)
            print(i+1, "/", len(holdout), flush=True)
    finally:
        rec.close()
    if voicepack.checksum(pack.verify()) != pack_sum:
        raise ValueError("Voice changed during the evaluation")
    result = machine_gate(holdout, made, [c.speaker for c in impostors], base, heard, lang)
    result.update(file_sha256=pack_sum, cases=sorted(cases), provenance="external" if upstream else "local-fit",
                  blind_pass=False, eligible_for_manual_review=False)
    if create_panel:
        private = dict(sorted(answers.items()))
        (folder / "private-key.json").write_text(json.dumps(private, indent=2)+"\n", encoding="utf-8")
    (folder / "metrics.json").write_text(json.dumps(result, indent=2)+"\n", encoding="utf-8")
    print("Machine checks", result["checks"], "Manual verification pending", folder)
    return result


if __name__ == "__main__":
    os.environ["DOT_CPU"] = "1"
    parser = ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    measure = sub.add_parser("measure")
    measure.add_argument("folder", type=Path)
    measure.add_argument("--voice", required=True)
    measure.add_argument("--language", required=True, choices=("zh", "en", "ja", "ko", "yue"))
    measure.add_argument("--reviewed", required=True, action="store_true",
                         help="I checked rights, separate recording sessions, single-speaker speech and transcripts.")
    measure.add_argument("--external-model", action="store_true", help="I verified that all reference material is new.")
    measure.add_argument("--panel", action="store_true", help="Keep matched WAV pairs privately in data/voice-lab")
    collect = sub.add_parser("ratings")
    collect.add_argument("folder", type=Path)
    collect.add_argument("--ratings", required=True, type=Path)
    args = parser.parse_args()
    if args.cmd == "measure":
        evaluate(args.folder.resolve(), args.voice, args.language, args.panel, args.external_model)
    else:
        folder = args.folder.resolve()
        if not folder.is_relative_to(CANDIDATES.resolve()) or not (folder / "private-key.json").is_file():
            raise ValueError("Use the private evaluation folder created with --panel")
        collect_blind_results(folder, args.ratings)
