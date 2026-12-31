"""Compare adaptive timing to the same decoder with fixed automatic pauses.

Use the verified local FLEURS evaluation subset. Expose each prediction to
the simulated clock only after its measured wall time for that waveform.
Each row describes the *first* automatic segment, not an entire manual turn.
"""
from __future__ import annotations
from time import perf_counter
from hashlib import sha256
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dot.resources import load_numpy
np = load_numpy()
from fleurs import ROOT, FILES, examples
from check_public_asr import norm, distance
from dot.engines import Recognizer
from dot.audio import Endpoint
from dot.speech_text import correct
from dot.runtime import require_memory
from tools.evidence import save


def replay(samples, silence, recognize, adaptive):
    class Prediction:
        def __init__(self, x):
            self.speech, seconds = recognize(x)
            self.when = pos + 16000 * seconds

        def done(self):
            return pos >= self.when

        def result(self):
            assert self.done()
            return self.speech

    endpoint = Endpoint(silence, on_candidate=Prediction, automatic=adaptive)
    for pos in range(0,len(samples),160):
        got = endpoint.feed(samples[pos:pos+160])
        if got is not None:
            return got[0], pos//16+10
    raise RuntimeError("No complete segment")


def run():
    rec = Recognizer()
    counts = {str(ms):dict(total=0, chars=0, unchanged_extra_ms=0, unchanged=0, earlier=0, changed=0, worse=0, better=0,
                            baseline_edits=0, adaptive_edits=0) for ms in (544,288)}
    try:
        rec.warm()
        assert rec.mix is not None
        for lang in FILES:
            for _, text, x in examples(lang):
                if len(text) > 30:
                    continue
                require_memory(100)
                samples = np.pad(x,(4800,22400))
                cache = {}
                def recognize(y):
                    key = sha256(y.tobytes()).digest()
                    if key not in cache:
                        start = perf_counter()
                        cache[key] = rec.decode(y), perf_counter() - start
                    return cache[key]
                for label, row in counts.items():
                    base,t0 = replay(samples,int(label),recognize,False)
                    early,t1 = replay(samples,int(label),recognize,True)
                    ref = norm(text)
                    a,b = (distance(ref,norm(correct(recognize(y)[0].text))) for y in (base,early))
                    row["total"] += 1
                    row["chars"] += len(ref)
                    row["earlier"] += int(t1<t0)
                    if np.array_equal(base,early):
                        row["unchanged"] += 1
                        row["unchanged_extra_ms"] += t1-t0
                    row["changed"] += int(not np.array_equal(base,early))
                    row["worse"] += int(b>a)
                    row["better"] += int(b<a)
                    row["baseline_edits"] += a
                    row["adaptive_edits"] += b
                if counts["544"]["total"]%10 == 0:
                    print("Replayed",counts["544"]["total"], flush=True)
    finally:
        rec.close()
    assert all(r["total"]==83 for r in counts.values())
    save(ROOT/"reports/endpoint-quality.json",dict(
        method="FLEURS, <=30 chars, first segment. Same dual ASR results after measured decode time. "
               "Control retains incomplete-opening extension but no adaptive pause. "
               "Unchanged extra time is summed only across identical returned audio.",
        settings=counts))
    print(counts)
    return int(any(r["worse"] for r in counts.values()))


if __name__ == "__main__":
    raise SystemExit(run())
