"""Wrap an unmodified NIAONiao v1 ZIP supplied by the owner for strictly local playback."""
import argparse
from pathlib import Path
import sys
import hashlib

import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from dot.niao import Voicebank
from dot.paths import TTS_HOME
from dot import reference,voicepack as vp


def package(source, dest):
    bank=Voicebank(source)
    if not all(name in bank.table for name in ("ge","ping","ni","hao","wo","shi")) or len(bank.table)!=463:
        raise ValueError("This recipe expects the Xin Ge Ping v1.0 beta voice bank")
    data=source.read_bytes()
    wave,hz=bank.generate("你好，我是葛平。今天阳光很好，我们一起看看新的内容。明天再见。",.93)
    vec,f0=reference.analyze(wave,hz,TTS_HOME)
    meta=dict(id="niao:geping",group="creator",order=8,kind="niao",lang="zh", f0=f0,
              zh="葛平 · 新葛平 1.0 β  ·  原音拼接",en="Ge Ping · Xin Ge Ping 1.0 beta  ·  Syllables",
              origin="Xin Ge Ping v1.0.beta · 2012-06-26 · supplied locally",
              license="Private local playback only · original voice bank retained verbatim · no redistribution")
    if dest.exists():
        result=vp.read(dest)
        if result.meta.get("sha256")!=hashlib.sha256(data).hexdigest() or result.key!=meta["id"]:
            raise FileExistsError(dest)
        result.verify()
    else:
        result=vp.write(dest,meta,model=source,vector=vec)
    if result.path.read_bytes()[result.offset:]!=data:
        raise ValueError("The wrapped bank differs from the original")
    second=Voicebank(result.path)
    check,_=second.generate("你好，我是葛平。今天阳光很好，我们一起看看新的内容。明天再见。",.93)
    assert np.array_equal(wave,check)
    print("Verified",result.path,len(bank.table),"units",f0,"Hz",result.meta["sha256"],flush=True)


if __name__=="__main__":
    opt=argparse.ArgumentParser(description=__doc__)
    opt.add_argument("source",type=Path)
    opt.add_argument("--install",action="store_true")
    args=opt.parse_args()
    folder=vp.folder(TTS_HOME) if args.install else ROOT/".work/niao-test/Voices"
    package(args.source,folder/"creator_niao_geping.voma")
