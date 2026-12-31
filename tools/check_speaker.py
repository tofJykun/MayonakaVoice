"""Local speaker-filter evaluation using official, SHA-checked public speech clips only."""
from pathlib import Path
import json
import sys
import subprocess
import hashlib
import time
import wave
import numpy as np
import soxr

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from dot.speaker import Speaker, unseal

BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/"
FILES = {
    "fangjun-sr-2":"c9209ff0cc83cb3c30b3efb376cec6df93f33ceb0f3c1a8eb28fced7a8d08409",
    "fangjun-test-sr-1":"9175e523081bf6a630ce72a55b05f92148eaafaf58cbbbe743686cd81c50848e",
    "fangjun-test-sr-2":"c55912144a28817a67d5eac806e5952ffcd29b82db3925f46d33df4c5f038907",
    "leijun-sr-1":"160a3d9bf5dd5038da8191b4430e1f3f751461613ae9489401b6b35a61b488ad",
    "leijun-test-sr-1":"36cda04ee4d10e38095de73b77c99e8e7c54347232967a9cde4cf54f7d496bab",
    "leijun-test-sr-2":"84b85e7413b5348303a95bd78813e4d669b4dc70fa5a99990b9860ca6fda91e8",
    "liudehua-sr-2":"0f0afddb99d381a23c899f464864f692dc21190cebbd4edf4ff695e10a107c9c",
    "liudehua-test-sr-1":"a855706ad8e8253e341e3f65892c66d7dfb4bdc83675bcf38b863f2f8d167553",
    "liudehua-test-sr-2":"2c9ba09e7fe9deca8bea0b67776c39665cad3a1036e7a8d3407d1e45e2ede23a",
}


def load(name):
    folder = ROOT / ".work/speaker"
    folder.mkdir(exist_ok=True,parents=True)
    path = folder / (name+".wav")
    if not path.exists():
        subprocess.run(["curl.exe","-fsSL","--proto","=https","--proto-redir","=https","--retry","3",
                        "--max-time","90","--output",str(path),BASE+path.name],check=True)
    if hashlib.sha256(path.read_bytes()).hexdigest()!=FILES[name]:
        raise ValueError(name)
    with wave.open(str(path)) as f:
        assert f.getsampwidth()==2
        y = np.frombuffer(f.readframes(f.getnframes()),"<i2").astype(np.float32)/32768.
        return soxr.resample(y.reshape(-1,f.getnchannels()).mean(axis=1), f.getframerate(),16000)


def main():
    from concurrent.futures import ThreadPoolExecutor
    from dot.settings import Settings
    with ThreadPoolExecutor(3) as pool:
        clips=dict(zip(FILES,pool.map(load,FILES)))
    speaker = Speaker()
    profiles = {}
    for key,x in clips.items():
        if "-test-" not in key:
            profiles[key.split("-")[0]]=speaker.enroll(x)
    rows = []
    threshold = Settings().speaker_threshold
    for name,x in clips.items():
        if "-test-" not in name:
            continue
        t=time.perf_counter()
        embedding = speaker.vector(x)
        sec=time.perf_counter()-t
        for account, profile in profiles.items():
            score=float(embedding @ unseal(profile))
            expected = name.startswith(account+"-")
            match = speaker.matches(x,profile,threshold)
            rows.append({"test":name,"enrolled":account,"expected":expected,"match":match,
                         "cosine":round(score,4),"ms":round(sec*1000,2)})
        print(name,[(r["enrolled"],r["cosine"]) for r in rows[-3:]],flush=True)
    report={"source":BASE,"threshold":threshold,"rows":rows}
    (ROOT/"reports").mkdir(exist_ok=True)
    (ROOT/"reports/speaker.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print("Correct",sum(r["match"]==r["expected"] for r in rows),"/",len(rows))
    return int(any(r["match"]!=r["expected"] for r in rows))


if __name__=="__main__":
    raise SystemExit(main())
