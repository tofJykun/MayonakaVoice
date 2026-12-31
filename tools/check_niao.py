"""Speech-only evaluation for v1 concatenative Mandarin banks. No original ZIP is copied to reports."""
import json
from pathlib import Path
import statistics
import sys
import time
import wave
import numpy as np
import soxr

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from dot.niao import Voicebank
from dot.engines import Recognizer
from tools.check_clarity import clean,edit,CASES


def run():
    target=ROOT/".work/niao-test"
    from dot.paths import TTS_HOME
    from dot import voicepack
    target.mkdir(parents=True,exist_ok=True)
    pack=voicepack.get(TTS_HOME,"niao:geping")
    bank=Voicebank(pack.verify() if pack else target/"Voices/creator_niao_geping.voma")
    rec=Recognizer(dual=False)
    rows=[]
    for i, text in enumerate(["你好，我是葛平。",*CASES[:8],"这三个文件我已经检查过了。","你有什么想问的吗？","让我们一起去看看。","说话的时候可以自然一点。"]):
        start=time.perf_counter()
        x,sr=bank.generate(text)
        ms=round(1000*(time.perf_counter()-start))
        audio=soxr.resample(x,sr,16000)
        result=rec.decode(audio)
        row=dict(text=text,heard=result.text,elapsed_ms=ms,s=float(round(len(x)/sr,2)),
                 n=len(clean(text)),errors=edit(clean(text),clean(result.text)))
        rows.append(row)
        print(text,result.text,ms,flush=True)
        with wave.open(str(target/f"test-{i:02}.wav"),"wb") as f:
            f.setparams((1,2,16000,0,"NONE","not compressed"))
            f.writeframes((np.clip(audio,-1,1)*30000).astype("<i2").tobytes())
    rec.close()
    report=dict(sentences=rows,median_ms=statistics.median(r["elapsed_ms"] for r in rows),
                errors=sum(r["errors"] for r in rows),n=sum(r["n"] for r in rows))
    print(report["errors"],"/",report["n"],"median ms",report["median_ms"])
    (target/"check.json").write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding="utf-8")
    (ROOT/"reports").mkdir(exist_ok=True)
    (ROOT/"reports/geping.json").write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding="utf-8")


if __name__=="__main__":
    run()
