"""Derive two small Japanese base embeddings using only local Kokoro synthesis."""
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dot.engines import Synthesizer
from dot.languages import PLUS, reference
from dot.ort import Session


def main():
    encoder = Session(PLUS / "campplus.onnx", gpu=False)
    tts = Synthesizer()
    tts.force_cpu = True
    for sid, base in enumerate((3, 92)):
        x, sr = tts.speak("大家好，今天阳光很好。我们可以开始了。", f"kokoro:{base}", 1.)
        vector = reference(x, sr, encoder)
        np.save(PLUS / f"base-{sid}.npy", vector, allow_pickle=False)
        print(base, vector.shape, np.linalg.norm(vector))
    encoder.close()


if __name__ == "__main__":
    main()
