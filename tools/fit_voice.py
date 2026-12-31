"""Build an approximate multi-clip .voma locally; never replaces an installed voice."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dot.resources import load_numpy

np = load_numpy()
from dot.paths import TTS_HOME
from dot import voicepack
from tools.voice_quality import independent, read_split, robust_fit

CANDIDATES = ROOT / "data/voice-lab"


def candidate(clips, name, lang, directory=CANDIDATES):
    name = " ".join(name.split())
    if not name or len(name) > 60 or not name.isprintable():
        raise ValueError("Use 1–60 printable characters")
    vector, f0 = robust_fit(clips)
    key = sha256(vector.tobytes() + name.encode() + lang.encode()).hexdigest()[:20]
    folder = directory / key
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (key + ".voma")
    metadata = dict(id="profile:" + key, zh=name, en=name, lang=lang, group="custom", f0=f0, approx=True,
                    method="OpenVoice robust multi-reference", reference_clips=len(clips),
                    reference_seconds=round(sum(c.voiced_seconds for c in clips), 2))
    if path.exists():
        pack = voicepack.read(path)
        if pack.key != metadata["id"] or not np.array_equal(pack.vector(), vector):
            raise FileExistsError(path)
    else:
        pack = voicepack.write(path, metadata, vector=vector)
    audit = dict(voice=pack.key, sha256=voicepack.checksum(pack.verify()), status="approximate / unverified",
                 method=metadata["method"], neural_weights_trained=False, language=lang,
                 active_seconds=metadata["reference_seconds"], train_clips=len(clips),
                 sessions=len({c.session for c in clips}), f0_hz=f0,
                 dataset=sha256("".join(sorted(c.audio_hash for c in clips)).encode("ascii")).hexdigest())
    report = folder / "fit.json"
    if report.exists() and json.loads(report.read_bytes()) != audit:
        raise ValueError("Candidate ID already exists with different provenance")
    report.write_text(json.dumps(audit, indent=2) + "\n", encoding="utf-8")
    return pack


def fit_dataset(dataset, name, lang):
    from dot.ort import Session
    from dot.runtime import require_memory
    from dot.speaker import Speaker
    require_memory(384)
    speaker = Speaker()
    enc = Session(TTS_HOME / "openvoice/tone_color_extract_model.onnx", gpu=False)
    try:
        clips = read_split(dataset / "train", speaker, enc)
    finally:
        enc.close()
    # Never tune the candidate against reserved speech. If already present,
    # check only separation before allowing the candidate to be saved.
    holdout = dataset / "holdout" / lang
    if holdout.exists():
        independent(clips, read_split(holdout, speaker))
    return candidate(clips, name, lang)


if __name__ == "__main__":
    os.environ["DOT_CPU"] = "1"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--name", required=True)
    parser.add_argument("--language", default="zh", choices=("zh","en","ja","ko","yue"))
    parser.add_argument("--reviewed", required=True, action="store_true",
                        help="I checked rights, transcripts, single-speaker identity and recording quality.")
    opts = parser.parse_args()
    pack = fit_dataset(opts.folder.resolve(), opts.name, opts.language)
    print("Approximate voice, verification pending. No recording, transcript or Codex data embedded.")
    print(pack.key, pack.path)
