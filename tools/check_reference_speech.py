"""Inspect short official speech-only voice examples locally. No media or embeddings included in reports."""
import json
from pathlib import Path
import sys
import hashlib

import numpy as np
import soxr

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from dot import reference
from dot.paths import TTS_HOME
from dot.engines import Recognizer


def main():
    directory = ROOT/".work/speech-pages/google"
    rec = Recognizer(dual=False)
    records, profiles = [], []
    try:
        for path in sorted(directory.glob("cmn-CN-*.wav")):
            samples,rate=reference.read_pcm(path)
            text=rec.decode(soxr.resample(samples,rate,16000))
            profile, f0=reference.analyze(samples,rate,TTS_HOME)
            vec=profile.reshape(-1)
            profiles.append(vec/np.linalg.norm(vec))
            row=dict(filename=path.name,sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                     rate=rate, duration=round(len(samples)/rate,2), f0=f0, lang=text.language, type=text.event)
            records.append(row)
            print(path.stem, f0, text.language, text.event, text.text[:20],flush=True)
    finally:
        rec.close()
    if not records:
        raise FileNotFoundError(directory)
    matrix=np.stack(profiles)
    print(np.round(matrix @ matrix.T,3))
    (directory/"reference-check.json").write_text(json.dumps(records,ensure_ascii=False,indent=2),encoding="utf-8")


if __name__=="__main__":
    main()
