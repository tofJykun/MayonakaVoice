"""Measure pause splitting and phrase-edge context on FLEURS. No network or audio devices."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import unicodedata

import numpy as np
from fleurs import DATA, ROOT, FILES, examples, REV

sys.path.insert(0, str(ROOT))
from dot.engines import Recognizer, detector
from dot.speech_text import correct

PADS = {"trim": (0, 0), "context": (256, 96)}


def norm(s):
    return "".join(c for c in unicodedata.normalize("NFKC", s).casefold() if c.isalnum())


def distance(a, b):
    # Levenshtein's unit insert, delete and substitute costs.
    prev = list(range(len(b)+1))
    for i, ca in enumerate(a, 1):
        curr = [i]
        for j, cb in enumerate(b, 1):
            curr.append(min(prev[j]+1, curr[-1]+1, prev[j-1]+(ca != cb)))
        prev = curr
    return prev[-1]


def segments(x, delay):
    vad = detector(delay)
    # 512 samples is a Silero frame. Feed as in the actual capture loop.
    found = []
    for pos in range(0, len(x)-511, 512):
        vad.accept_waveform(x[pos:pos+512])
        if not vad.empty():
            seg = vad.front
            found.append((seg.start, seg.start + len(seg.samples)))
            vad.pop()
    return found


def metrics(rows):
    if not rows:
        return {"n": 0}
    out = {"n": len(rows), "chars": sum(r["chars"] for r in rows),
           "unvoiced": sum(r["segments320"] == 0 for r in rows)}
    for ms in (320, 480, 672):
        out["split_" + str(ms)] = sum(r[f"segments{ms}"] > 1 for r in rows)
    for name in PADS:
        e = sum(r[name]["edits"] for r in rows)
        out[name] = {"language": sum(r[name]["matched"] for r in rows),
                     "exact": sum(r[name]["edits"] == 0 for r in rows),
                     "edits": e, "cer": round(e / out["chars"], 5)}
    return out


def evaluate(model, lang, name, text, clip):
    x = np.pad(clip, (4800, 19200))
    ref = norm(text)
    result = {"lang": lang, "file": name, "raw_chars": len(text), "chars": len(ref),
              "seconds": round(len(clip)/16000., 3)}
    spans = segments(x, 320)
    result["segments320"] = len(spans)
    for ms in (480, 672):
        result[f"segments{ms}"] = len(segments(x, ms)) if len(spans) > 1 else len(spans)
    # Join across pauses for this *paired* test. Splits are reported separately
    # so a recognition comparison is not conflated with automatic end detection.
    if spans:
        left, right = spans[0][0], spans[-1][1]
    for key, (pre, post) in PADS.items():
        if spans:
            sample = x[max(0, left-16*pre):right+16*post]
            transcript = model.decode(sample)
            actual = norm(correct(transcript.text))
            detected = transcript.language
        else:
            actual = detected = ""
        result[key] = {"edits": distance(ref, actual), "matched": detected == lang}
    return result


def summarize(rows):
    stats = {"source": "https://huggingface.co/datasets/google/fleurs/tree/" + REV,
             "test_prefix_mib": {k: v[1] for k, v in FILES.items()},
             "normalization": "Unicode NFKC, casefold, alphanumeric only. No script or numeral conversion.",
             "metric": "Character edits / reference characters. Lower is better. Context is 256 ms before and 96 ms after.",
             "endpoint": "Counts recordings split by VAD. ASR uses the complete first-to-last speech extent.",
             "languages": {}}
    for lang in FILES:
        group = [r for r in rows if r["lang"] == lang]
        stats["languages"][lang] = {
            "all": metrics(group),
            "up_to_30": metrics([r for r in group if r["raw_chars"] <= 30]),
            "single_at_320": metrics([r for r in group if r["segments320"] == 1])}
    stats["all"] = metrics(rows)
    stats["up_to_30"] = metrics([r for r in rows if r["raw_chars"] <= 30])
    return stats


def run():
    path = DATA / "asr-v1.jsonl"
    rows = []
    if "--resume" in sys.argv and path.exists():
        rows = [json.loads(s) for s in path.read_text(encoding="utf-8").splitlines()]
    seen = {(r["lang"], r["file"]) for r in rows}
    model = Recognizer()
    try:
        model.warm()
        with path.open("a" if seen else "w", encoding="utf-8") as file:
            for lang in FILES:
                for name, text, clip in examples(lang):
                    if (lang, name) in seen:
                        continue
                    row = evaluate(model, lang, name, text, clip)
                    rows.append(row)
                    file.write(json.dumps(row) + "\n")
                    file.flush()
                    if len(rows) % 40 == 0:
                        print(len(rows), lang, flush=True)
                print(lang, metrics([r for r in rows if r["lang"] == lang]), flush=True)
        stats = summarize(rows)
        print(stats["all"], flush=True)
        assert len(rows) == 525, len(rows)
        target = ROOT / "reports" / "public-asr.json"
        target.parent.mkdir(exist_ok=True)
        target.write_text(json.dumps(stats, indent=2) + "\n", encoding="utf-8")
    finally:
        model.close()


if __name__ == "__main__":
    run()
