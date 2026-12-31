"""Benchmark Smart Turn v3.2 separately from the desktop TTS runtime."""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
import sys

import numpy as np


@lru_cache(maxsize=1)
def _features():
    # 80 Slaney-normalized triangular filters over 201 real FFT bins.
    mel = np.linspace(0, 15 + np.log(8) * 27 / np.log(6.4), 82)
    edges = np.where(mel < 15, mel * (1000/15), 1000 * 6.4 ** ((mel - 15) / 27))
    left, middle, right = edges[:-2, None], edges[1:-1, None], edges[2:, None]
    hz = np.arange(201) * 40.
    rises = (hz - left) / (middle - left)
    falls = (right - hz) / (right - middle)
    weights = np.maximum(0., np.minimum(rises, falls)) * (2 / (right - left))
    return np.hanning(401)[:-1].astype("f"), weights.astype("f")


def logmel(samples):
    buf = np.zeros(128000, np.float32)
    n = min(len(samples), len(buf))
    if n:
        buf[-n:] = samples[-n:]
    buf -= buf.mean()
    buf /= np.sqrt(np.mean(buf * buf) + 1e-7)
    hann, filters = _features()
    x = np.pad(buf, 200, mode="reflect")
    frames = np.lib.stride_tricks.sliding_window_view(x, 400)[:-1:160]
    power = np.abs(np.fft.rfft(frames * hann)) ** 2
    # Sparse mel filters have at most two non-zero weights per FFT bin.
    bands = np.maximum(1e-10, filters @ power.T)
    log = np.log10(bands)
    return np.ascontiguousarray((np.maximum(log, log.max() - 8.) + 4.) * .25, dtype="f")[None]


class TurnModel:
    def __init__(self):
        from dot.engines import ASR_HOME
        import onnxruntime as ort
        model = ASR_HOME / "smart-turn-v3.2-cpu.onnx"
        opt = ort.SessionOptions()
        opt.intra_op_num_threads = 2
        opt.inter_op_num_threads = 1
        opt.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.session = ort.InferenceSession(str(model), sess_options=opt, providers=["CPUExecutionProvider"])

    def score(self, audio):
        value = self.session.run(None, {"input_features": logmel(audio)})[0]
        return float(value.reshape(-1)[0])


def report(rows):
    results = {}
    for code in ["zh", "en", "ja", "ko", "yue", "all"]:
        recordings = [r for r in rows if r["lang"] == code or code == "all"]
        clips = [r["spans"] for r in recordings if r["spans"]]
        pauses = [s for q in clips for s in q[:-1]]
        ends = [q[-1] for q in clips]
        results[code] = {"recordings": len(recordings), "interior_pauses": len(pauses),
                         "interior_scored_incomplete": sum(s["score"] <= .5 for s in pauses),
                         "endpoints": len(ends), "end_scored_incomplete": sum(s["score"] <= .5 for s in ends)}
    return {"model": "Pipecat Smart Turn v3.2 CPU", "threshold": .5,
            "method": "Each 320 ms boundary, 256 ms leading and 96 ms trailing context. FLEURS speech.",
            "caveat": "An interior pause in a read passage may already be a valid conversational turn end.",
            "enabled_in_app": False, "groups": results}


def main():
    from fleurs import ROOT, examples, FILES
    sys.path.insert(0, str(ROOT))
    from dot.engines import detector
    from dot.signal import DetectionLevel
    model = TurnModel()
    rows = []
    for lang in FILES:
        for _, _, audio in examples(lang):
            x = np.pad(audio, (4800, 19200))
            level = DetectionLevel()
            vad = detector(320)
            parts = []
            begin = None
            for pos in range(0, len(x)-511, 512):
                vad.accept_waveform(level.apply(x[pos:pos+512]))
                if not vad.empty():
                    seg = vad.front
                    if begin is None:
                        begin = max(0, int(seg.start)-4096)
                    end = int(seg.start)+len(seg.samples)+1536
                    vad.pop()
                    parts.append({"score": round(model.score(x[begin:end]), 4)})
            rows.append({"lang": lang, "spans": parts})
        print(lang, len(rows), flush=True)
    target = ROOT / "reports" / "turn-model.json"
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps(report(rows), indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
