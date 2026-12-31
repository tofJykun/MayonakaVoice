"""Local smoke tests with upstream WAVs and freshly generated speech."""
from time import perf_counter as clock
import sys
from pathlib import Path
import wave
import numpy as np
import soxr

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dot.engines import Recognizer, Synthesizer, SENSE, RATE


def run(threads):
    t0 = clock()
    rec = Recognizer(threads)
    print("Recognizer", threads, "threads", round(clock() - t0, 3), flush=True)
    rec.warm()
    for wav in sorted((SENSE / "test_wavs").glob("*.wav")):
        with wave.open(str(wav)) as f:
            x = np.frombuffer(f.readframes(f.getnframes()), "<i2").astype("float32") / 32768
        t0 = clock()
        result = rec.decode(x)
        print(wav.stem, round(len(x)/RATE, 2), round(clock()-t0,3), result,flush=True)
    synth = Synthesizer(threads)
    for voice in sys.argv[2:] or ["kokoro:3", "melo:0"]:
        for txt in ["你好。", "语音助手准备好了。", "请帮我检查 Python 代码。", "Hello, nice to meet you.", "明天早上八点出发，我们先到地铁站集合，然后一起去公司开会。"]:
            t0 = clock()
            y, sr = synth.speak(txt, voice)
            synth_time = clock() - t0
            t0 = clock()
            back = rec.decode(soxr.resample(y, sr, RATE))
            print(voice,txt,round(synth_time,3),round(len(y)/sr,2),round(clock()-t0,3),back,flush=True)


if __name__ == "__main__":
    run(int(sys.argv[1]) if len(sys.argv)>1 else 4)
