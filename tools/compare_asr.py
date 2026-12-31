"""Compare local multilingual options on generated code-switching and public speech samples."""
import sys
import json
from pathlib import Path
from time import perf_counter as clock
import wave
import numpy as np
import soxr

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from dot.engines import ASR_HOME, SENSE, so, Synthesizer, Recognizer
from tools.bench import INPUTS


def models():
    yield "sense", Recognizer(dual=False).rec
    p = next(ASR_HOME.glob("*2025-09-09"))
    yield "sense_yue", so.OfflineRecognizer.from_sense_voice(
        model=str(p/"model.int8.onnx"), tokens=str(p/"tokens.txt"), language="auto", use_itn=True, num_threads=4)
    p = next(ASR_HOME.glob("*2026-06-03"))
    yield "xasr", so.OfflineRecognizer.from_transducer(
        encoder=str(next(p.glob("encoder*.onnx"))), decoder=str(next(p.glob("decoder*.onnx"))),
        joiner=str(next(p.glob("joiner*.onnx"))), tokens=str(p/"tokens.txt"),num_threads=4)
    p = next(ASR_HOME.glob("*2025-10-07"))
    yield "para", so.OfflineRecognizer.from_paraformer(
        paraformer=str(p/"model.int8.onnx"), tokens=str(p/"tokens.txt"),num_threads=4)


def run():
    data = {}
    synth = Synthesizer()
    for txt in INPUTS + ["请帮我检查一下 Python 环境。", "我的电脑使用 Windows 系统。", "帮我打开 Visual Studio Code。",
                         "今天我想学一下 machine learning。","用 Git 提交这个文件。", "我喜欢 coffee 和 chocolate。",
                         "把这个文件保存成 PDF 格式。", "请用 English 回答这个问题。", "请打开新的 Codex 会话。",
                         "Please open the project directory.", "请把 GPU 温度显示在屏幕上。"]:
        y,sr = synth.speak(txt,"kokoro:3")
        data[txt]=np.pad(soxr.resample(y,sr,16000),(1120,1600))
    for wav in sorted((SENSE / "test_wavs").glob("*.wav")):
        with wave.open(str(wav)) as f:
            data[wav.stem] = np.frombuffer(f.readframes(f.getnframes()), "<i2").astype("float32") / 32768
    result = {}
    for key, model in models():
        rows=[]
        for txt,audio in data.items():
            t=clock()
            s=model.create_stream()
            s.accept_waveform(16000,audio)
            model.decode_stream(s)
            took = round((clock()-t)*1000)
            rows.append({"target":txt, "heard":s.result.text.strip(), "lang":s.result.lang, "ms":took})
        result[key]=rows
        print(key,"p50",np.median([r["ms"] for r in rows]),"p95",np.percentile([r["ms"] for r in rows],95),flush=True)
        (ROOT/"reports/asr-comparison.json").write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding="utf-8")
    for items in zip(*result.values()):
        print(" | ".join(x["heard"] for x in items))


if __name__=="__main__":
    run()
