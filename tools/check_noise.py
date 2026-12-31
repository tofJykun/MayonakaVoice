"""Replay deterministic non-speech sources at four levels through capture. No device input."""
import json
from pathlib import Path
import sys
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dot.audio import Endpoint


def scenes(seed):
    rng = np.random.default_rng(seed)
    n = 16000 * 12
    t = np.arange(n) / 16000
    noise = rng.standard_normal(n)
    spectrum = np.fft.rfft(noise)
    freq = np.fft.rfftfreq(n)
    pink = np.fft.irfft(spectrum / np.sqrt(.002 + freq))
    rumble = np.fft.irfft(spectrum / (.0008 + freq))
    fan = rumble + .9 * noise + np.sin(t * 2*np.pi*90) + np.sin(t * 2*np.pi*120)
    hum = np.sin(t * 2*np.pi*50) + .3 * np.sin(t*np.pi*200) + .07 * noise
    taps = (rng.uniform(size=n) < .00025).astype("f")
    click = np.convolve(taps, np.exp(-np.arange(2000)/220), mode="same") * pink + .004 * noise
    for name, x in [("white", noise), ("pink", pink), ("rumble", rumble),
                    ("fan", fan), ("hum", hum), ("clicks", click)]:
        for amp in [.0004, .002, .008, .02]:
            y = np.clip(x / np.std(x) * amp, -1, 1).astype("f")
            yield name, seed, amp, np.pad(y, (1600, 32000))


def run():
    report = {"method": "12-second generated noise, 5 seeds and 4 amplitudes per source. No microphone.",
              "silence_ms": 320, "tested": 0, "noise_seconds": 0, "by_kind": {}, "triggers": []}
    for seed in range(5):
        for name, idx, amp, x in scenes(seed):
            ep = Endpoint(320)
            for i in range(0, len(x), 160):
                if ep.feed(x[i:i+160]) is not None:
                    report["triggers"].append({"kind": name, "seed": idx, "rms": amp})
                    break
            report["tested"] += 1
            report["noise_seconds"] += 12
            report["by_kind"][name] = report["by_kind"].get(name, 0) + 1
    print(report, flush=True)
    target = ROOT / "reports" / "noise.json"
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    assert report["tested"] == 120 and not report["triggers"]


if __name__ == "__main__":
    run()
