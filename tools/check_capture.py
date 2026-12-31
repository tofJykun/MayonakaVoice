"""Compare old/new natural speech segmentation separately from ASR on whole utterances.
Uses only FLEURS prefixes downloaded by tools/fleurs.py. No microphone or Codex access.
"""
from pathlib import Path
import json
import sys
import numpy as np
from fleurs import DATA, ROOT, FILES, examples, REV
from check_public_asr import norm, distance, Recognizer, correct, detector
from dot.audio import Endpoint
from dot.signal import DetectionLevel, has_dynamics


def spans(x):
    level = DetectionLevel()
    vad = detector(320)
    found = []
    for pos in range(0, len(x)-511, 512):
        vad.accept_waveform(level.apply(x[pos:pos+512]))
        if not vad.empty():
            seg = vad.front
            start = int(seg.start)
            end = start + len(seg.samples)
            vad.pop()
            if has_dynamics(x[max(0, start-Endpoint.BEFORE):end+Endpoint.AFTER]):
                found.append((start, end))
    return found


def examine(rec, lang, name, text, audio):
    x = np.pad(audio, (4800, 19200))
    parts = spans(x)
    ref = norm(text)
    row = {"lang": lang, "file": name, "n": len(text), "chars": len(ref),
           "punctuated_inside": any(c in "，。、？；！：,.!?;:" for c in text.strip()[:-1]),
           "segments": len(parts)}

    def transcribe(signal):
        if signal is None:
            return {"edits": len(ref), "language": False}
        r = rec.decode(signal)
        return {"edits": distance(ref, norm(correct(r.text))), "language": r.language == lang}

    # The first auto boundary is the conservative case without a predictive
    # extension. Neither transcription uses an external service or supplied text.
    real = Endpoint(320)
    first = None
    for pos in range(0, len(x), 160):
        result = real.feed(x[pos:pos+160])
        if result is not None:
            first = result[0]
            break
    row["first"] = transcribe(first)
    whole = x[max(0, parts[0][0]-Endpoint.BEFORE):parts[-1][1]+Endpoint.AFTER] if parts else None
    row["extent"] = row["first"] if np.array_equal(first, whole) else transcribe(whole)
    return row


def summary(rows):
    if not rows:
        return {"n": 0}
    out = {"n": len(rows), "reference_chars": sum(r["chars"] for r in rows),
           "no_detection": sum(r["segments"] == 0 for r in rows),
           "multiple_segments": sum(r["segments"] > 1 for r in rows)}
    for key in ["first", "extent"]:
        errors = sum(r[key]["edits"] for r in rows)
        out[key] = {"language": sum(r[key]["language"] for r in rows),
                    "exact": sum(r[key]["edits"] == 0 for r in rows),
                    "edits": errors, "cer": round(errors / out["reference_chars"], 5)}
    return out


def run():
    target = DATA / "capture-v2.jsonl"
    rows = []
    if "--resume" in sys.argv and target.exists():
        rows = [json.loads(s) for s in target.read_text().splitlines()]
    seen = {(r["lang"], r["file"]) for r in rows}
    model = Recognizer()
    try:
        model.warm()
        with target.open("a" if seen else "w", encoding="utf-8") as file:
            for lang in FILES:
                for name, text, clip in examples(lang):
                    if (lang, name) in seen:
                        continue
                    row = examine(model, lang, name, text, clip)
                    rows.append(row)
                    file.write(json.dumps(row) + "\n")
                    file.flush()
                    if len(rows) % 40 == 0:
                        print(len(rows), lang, flush=True)
                print(lang, summary([r for r in rows if r["lang"] == lang]), flush=True)
    finally:
        model.close()
    assert len(rows) == 525, len(rows)
    doc = {"source": "https://huggingface.co/datasets/google/fleurs/tree/" + REV,
           "normalization": "Unicode NFKC, casefold, alphanumeric. No script or numeral conversion.",
           "measure": "Character edit ratio. First auto segment at 320 ms without prediction vs entire speech extent.",
           "context_ms": [Endpoint.BEFORE//16, Endpoint.AFTER//16], "languages": {}}
    for group in [*FILES, "all"]:
        part = [r for r in rows if group == "all" or r["lang"] == group]
        short = [r for r in part if r["n"] <= 30]
        doc["languages"][group] = {"all": summary(part), "up_to_30": summary(short),
                                   "up_to_30_no_inner_punctuation": summary([r for r in short if not r["punctuated_inside"]])}
    print(doc["languages"]["all"], flush=True)
    report = ROOT / "reports" / "public-capture.json"
    report.parent.mkdir(exist_ok=True)
    report.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    run()
