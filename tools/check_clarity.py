"""Round-trip fixed short utterances, with an explicit character-level comparison.

ASR disagreement is a diagnostic proxy. This does not measure speaker similarity or human ratings.
"""
from pathlib import Path
import json
import multiprocessing
import re
import sys
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
CASES = (
    "语音助手准备好了。",
    "你好，今天想聊点什么？",
    "今天先完成报告，然后检查数据。",
    "我已经检查过了，可以继续。",
    "请在左边选择一个会话。",
    "好的，我来帮你看看。",
    "明天上午十点开会。",
    "这个文件在项目目录里。",
    "请用 Python 检查代码。",
    "I can help with that.",
)


def clean(text):
    return re.sub(r"[\W_]", "", unicodedata.normalize("NFKC", text).casefold())


def edit(a, b):
    row = list(range(len(b)+1))
    for i, ca in enumerate(a, 1):
        next_row = [i]
        for j, cb in enumerate(b, 1):
            next_row.append(min(next_row[-1]+1,row[j]+1,row[j-1]+int(ca!=cb)))
        row = next_row
    return row[-1]


def main():
    import numpy as np
    import soxr
    from dot.engines import Recognizer, Synthesizer, CUDA
    from dot.speech_text import for_speech, speech_plan
    from tools.bench import VOICES
    rec, synth = Recognizer(), Synthesizer()
    reports = ROOT / "reports"
    reports.mkdir(exist_ok=True)
    results = []
    try:
        for voice in sys.argv[1:] or VOICES:
            for case, source in enumerate(CASES):
                samples = []
                pronunciations = speech_plan(for_speech(source),voice,fast=CUDA)
                for part, key, lang in pronunciations:
                    y, rate = synth.speak(part,key,lang=lang)
                    samples.append(soxr.resample(y,rate,16000))
                data = np.concatenate(samples)
                result = rec.decode(data)
                padded = rec.decode(np.pad(data,(2800,3200)))
                row = {"voice":voice, "case":case, "expected":source, "heard":result.text,
                       "padded_heard":padded.text, "padded_errors":edit(clean(source), clean(padded.text)),
                       "language":result.language, "duration":round(len(data)/16000,2),
                       "errors":edit(clean(source),clean(result.text)), "length":len(clean(source))}
                results.append(row)
                if row["errors"]:
                    print(voice,case,row["errors"],result.text,flush=True)
            test = [r for r in results if r["voice"] == voice]
            print(voice,"exact",sum(r["errors"]==0 for r in test),"/",len(test),
                  "distance",sum(r["errors"] for r in test),"/",sum(r["length"] for r in test),flush=True)
            (reports/"clarity.json").write_text(json.dumps(results,indent=2,ensure_ascii=False),encoding="utf-8")
    finally:
        if synth.converter:
            synth.converter.close()
        rec.close()


if __name__=="__main__":
    multiprocessing.freeze_support()
    main()
