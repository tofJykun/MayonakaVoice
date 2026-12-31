"""Build a static local index of speech previews, for use without a web server."""
import json
from pathlib import Path
import sys
import wave
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dot.provenance import evidence
NATIVE = (
    ("ai-yue.wav", "粤语女声", "Cantonese", "yue:0"),
    ("ai-ja.wav", "日语 · 原生朗读", "Japanese · Native", ""),
    ("ai-ko.wav", "韩语 · 原生朗读", "Korean · Native", ""),
)


def index():
    voices = json.loads((ROOT/"reports/voices.json").read_bytes())
    data = [(v["file"], v["label"], v["label_en"], v["voice"], v["group"]) for v in voices]
    data += [(*row, "native") for row in NATIVE if (ROOT/"samples"/row[0]).exists()]
    rows = []
    for name, zh, en, key, group in data:
        filename = "samples/"+name
        path = ROOT / filename
        if path.resolve().parent != (ROOT/"samples").resolve() or path.suffix != ".wav":
            raise ValueError("Unexpected sample filename")
        with wave.open(str(path)) as wav:
            assert wav.getnchannels() == 1 and wav.getsampwidth() == 2
            x = np.frombuffer(wav.readframes(wav.getnframes()), "<i2").astype(np.float32)
            t = len(x) / wav.getframerate()
        levels = np.asarray([np.mean(block**2)**.35 for block in np.array_split(x, 64)])
        assert np.isfinite(levels).all() and levels.max() > 0
        bars = (2 + 28 * levels / levels.max()).round().astype(int).tolist()
        rows.append(dict(file=filename, zh=zh, en=en, key=key, group=group, seconds=round(t, 2), bars=bars,
                         evidence=[evidence(key), evidence(key, True)]))
    return rows


if __name__ == "__main__":
    rows = index()
    text = "const DOT_SAMPLES = " + json.dumps(rows, ensure_ascii=False, separators=(",", ":")) + ";\n"
    (ROOT / "assets" / "samples.js").write_text(text, encoding="utf-8")
    print("Indexed", len(rows), "local previews.")
