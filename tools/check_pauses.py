"""Replay all 83 FLEURS short texts through each real automatic pause setting and F8."""
import json
from pathlib import Path
import sys
import numpy as np
from fleurs import ROOT, examples, FILES
from check_public_asr import norm, distance, Recognizer, correct
from dot.audio import Endpoint


def listen(x, mode):
    manual = mode == "F8"
    engine = Endpoint(320 if manual else int(mode), manual=manual)
    y = np.pad(x, (4800, 0 if manual else 22400))
    for pos in range(0, len(y), 160):
        heard = engine.feed(y[pos:pos+160])
        if heard is not None:
            return heard[0]
    if manual:
        heard = engine.finish()
        if heard is not None:
            return heard[0]
    return np.empty(0, "f")


def report(rows):
    if not rows:
        return {"n": 0}
    out = {"n": len(rows), "reference_chars": sum(r["chars"] for r in rows)}
    for mode in rows[0]["modes"]:
        scores = [r["modes"][mode] for r in rows]
        errors = sum(r["edits"] for r in scores)
        out[mode] = {"nonempty": sum(r["nonempty"] for r in scores),
                     "language": sum(r["language"] for r in scores),
                     "exact": sum(r["edits"] == 0 for r in scores),
                     "edits": errors, "cer": round(errors / out["reference_chars"], 5)}
    return out


def run():
    rows = []
    rec = Recognizer()
    try:
        rec.warm()
        for lang in FILES:
            for name, text, x in examples(lang):
                if len(text) > 30:
                    continue
                ref = norm(text)
                row = {"lang": lang, "chars": len(ref), "modes": {}}
                last = None
                for mode in ("224", "288", "320", "480", "544", "672", "F8"):
                    data = listen(x, mode)
                    if last is None or not np.array_equal(data, last):
                        dec = rec.decode(data)
                        actual = norm(correct(dec.text))
                        result = {"nonempty": bool(actual), "language": dec.language == lang,
                                  "edits": distance(ref, actual)}
                        last = data
                    row["modes"][mode] = result
                rows.append(row)
                if len(rows) % 20 == 0:
                    print(len(rows), lang, flush=True)
    finally:
        rec.close()
    assert len(rows) == 83
    doc = {"method": "Each FLEURS recording of at most 30 original characters, first automatic segment "
                     "without prediction vs manual hold to end. NFKC, alphanumeric, casefold.",
           "all": report(rows), "languages": {lang: report([r for r in rows if r["lang"] == lang]) for lang in FILES}}
    target = ROOT / "reports" / "pauses.json"
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    print(doc["languages"]["zh"], flush=True)


if __name__ == "__main__":
    run()
