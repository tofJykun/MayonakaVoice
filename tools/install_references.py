"""Package local-only timbre approximations of selected spoken examples. No sample audio is embedded."""
from pathlib import Path
import argparse
import hashlib
import sys
import json
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from dot import reference, voicepack as vp
from dot.paths import TTS_HOME
EXAMPLES=ROOT/".work/speech-pages"
GOOGLE="https://docs.cloud.google.com/text-to-speech/docs/list-voices-and-types"
VSINGERS=(
    ("yanhe", "言和", "Yan He", "BV1wgHXeYEo1"),
    ("longya", "乐正龙牙", "Yuezheng Longya", "BV1i8tTeCEWw"),
    ("moke", "徵羽摩柯", "Zhiyu Moke", "BV1katLe5Efn"),
)


def example(name,zh,en,group,f0,origin,vector,order,*,digest=""):
    return dict(id="profile:"+name, zh=zh, en=en, lang="zh", f0=int(f0), group=group, order=order,
                origin=origin, example_sha256=digest, approx=True, license="Local approximation · do not redistribute"),vector


def google():
    folder=EXAMPLES/"google"
    records=json.loads((folder/"reference-check.json").read_bytes())
    for i,letter in enumerate("ABCD"):
        filename=f"cmn-CN-Wavenet-{letter}.wav"
        info=next(x for x in records if x["filename"]==filename)
        file=folder/filename
        digest=hashlib.sha256(file.read_bytes()).hexdigest()
        if info["type"]!="Speech" or info["lang"]!="zh" or digest!=info["sha256"]:
            raise ValueError(filename)
        vec,f0=reference.analyze(*reference.read_pcm(file),TTS_HOME)
        gender="女声" if letter in "AD" else "男声"
        en="F" if letter in "AD" else "M"
        yield example("google_"+letter.lower(),f"Google 普通话{gender} {letter} · 本地近似",
                      f"Google Mandarin {en} {letter} · Local approximation","google",f0,
                      GOOGLE+"#cmn-CN-Wavenet-"+letter,vec,110+i,digest=digest)


def tutorial(source):
    with np.load(EXAMPLES/"spoken"/(source+"-metrics.npz"),allow_pickle=False) as data:
        if int(data["seconds"])<8 or not 165<=int(data["f0"])<=360:
            raise ValueError("Check the selected speech windows")
        yield example("cinderella_cn","Cinderella小辛 · 解说女声 · 本地近似",
                      "Cinderella Xiao Xin · Narrator · Approx.","creator",int(data["f0"]),
                      "https://www.bilibili.com/video/"+source+"/",data["vector"],9)


def vsingers():
    for i,(name,zh,en,bvid) in enumerate(VSINGERS):
        with np.load(EXAMPLES/"spoken"/(bvid+"-metrics.npz"),allow_pickle=False) as data:
            length=int(data["seconds"])
            f0=int(data["f0"])
            if length<4 or not 90<=f0<=435 or not np.isfinite(data["vector"]).all():
                raise ValueError(f"Check the selected speech windows for {zh}")
            meta,vec=example("vs_"+name,zh+" · 嘻V日常 · 对白近似",
                             en+" · XiV dialogue · Approx.","chinese",f0,
                             f"https://www.bilibili.com/video/{bvid}/",data["vector"],60+i)
            meta["reference_seconds"]=min(length,24)
            yield meta,vec


def narration():
    # Pick a real reference close to all three clips, not a synthetic average.
    ids=("BV17g4y1H7wo","BV1g1HmePEDx","BV1zN4y1V7mh")
    vectors=[]
    pitch=[]
    for bvid in ids:
        with np.load(EXAMPLES/"spoken"/(bvid+"-metrics.npz"),allow_pickle=False) as data:
            if int(data["seconds"])<12 or not 85<=int(data["f0"])<=165:
                raise ValueError(f"Check the speech windows for {bvid}")
            vectors.append(data["vector"].reshape(-1))
            pitch.append(int(data["f0"]))
    norm=np.asarray(vectors)
    norm=norm/np.linalg.norm(norm,axis=1,keepdims=True)
    similarity=norm@norm.T
    if not np.isfinite(similarity).all() or similarity.min()<.55:
        raise ValueError("Check that the three references have comparable timbre")
    i=int(similarity.sum(1).argmax())
    yield example("worldfood_cn","世界美食official · 解说男声 · 本地近似",
                  "World Food official · Narrator · Approx.","creator",pitch[i],
                  f"https://www.bilibili.com/video/{ids[i]}/",vectors[i],10)


def talk():
    for name,zh,en,source in (
        ("yukari","结月缘 · 結月ゆかり","Yuzuki Yukari","https://www.ah-soft.com/voiceroid/yukari/"),
    ):
        with np.load(EXAMPLES/"ja"/(name+"-metrics.npz"),allow_pickle=False) as data:
            if float(data["seconds"])<1.5 or not 105<=int(data["f0"])<=410:
                raise ValueError("Check the selected Japanese dialogue")
            meta,vec=example(name,zh+" · 对白近似",en+" · Talk · Approx.","vocaloid",
                             int(data["f0"]),source,data["vector"],89,digest=str(data["sha256"]))
            meta.update(lang="ja",reference_seconds=round(float(data["seconds"]),2))
            yield meta,vec


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install",action="store_true")
    parser.add_argument("--tutorial",default="BV12j411S7Vt")
    parser.add_argument("--vsingers",action="store_true")
    parser.add_argument("--narration",action="store_true")
    parser.add_argument("--talk",action="store_true")
    args=parser.parse_args()
    folder=vp.folder(TTS_HOME) if args.install else ROOT/".work/reference-test/Voices"
    if args.narration:
        selected=narration()
    elif args.talk:
        selected=talk()
    elif args.vsingers:
        selected=vsingers()
    else:
        selected=[*google(),*tutorial(args.tutorial)]
    for meta,vec in selected:
        if args.install:
            from dot.settings import VOICE_UPGRADES
            successor = VOICE_UPGRADES.get(meta["id"])
            if successor and vp.get(TTS_HOME,successor):
                print("Skipping older reference",meta["id"],"already replaced by",successor)
                continue
        path=folder/(meta["id"].replace(":","_")+".voma")
        if path.exists():
            pack=vp.read(path)
            if pack.key!=meta["id"] or not np.allclose(pack.vector(),vec,rtol=1.e-4,atol=2.e-5):
                raise FileExistsError(path)
        else:
            pack=vp.write(path,meta,vector=vec)
        print(pack.key,pack.meta["f0"],pack.verify(),flush=True)


if __name__=="__main__":
    main()
