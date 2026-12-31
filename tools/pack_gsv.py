"""Assemble paired v2Pro graphs and fixed reference features as one .voma file."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys
import json

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from dot.resources import load_numpy
np=load_numpy()
from dot.voicepack import write,checksum
from dot.semantic import pronounce_ids
from tools.gsv_phones import table
from tools.v2pro_source import WORK,CLEAN


def assemble(dest,semantic,acoustic,ref_audio,ref_phones,profile,meta):
    for path in (dest,semantic,acoustic):
        if not path.resolve().is_relative_to(ROOT.resolve()):
            raise ValueError("Build voice files inside the private workspace")
    digest=checksum(semantic)
    receipt=json.loads(semantic.with_suffix(".json").read_bytes())
    if receipt.get("cache_layout")!="bounded" or receipt.get("sha256")!=digest:
        raise ValueError("Check the semantic graph with v2pro_semantic.py --check-only before packaging")
    info=dict(meta,kind="gsv",architecture="v2Pro",lang="zh",sample_rate=32000,cache_layout="bounded",
              approx=True,codes=ref_audio,phones=ref_phones,syllables=table(),semantic_file_sha256=digest,
              acoustic_file_sha256=checksum(acoustic),upstream_notice=(CLEAN/"LICENSE").read_text(encoding="utf8"))
    item=write(dest,info,model=(semantic,acoustic),vector=profile)
    print("Verified",item.verify().name,item.key,item.offset,item.meta["size"],flush=True)
    return item


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("--gpt",required=True)
    p.add_argument("--sovits",required=True)
    p.add_argument("--ref",required=True)
    p.add_argument("--voice",required=True)
    p.add_argument("--title",required=True)
    p.add_argument("--english",required=True)
    p.add_argument("--group",default="custom")
    p.add_argument("--order",type=int,default=200)
    p.add_argument("--text")
    p.add_argument("--output",type=Path)
    args=p.parse_args()
    folder=args.folder.resolve()
    if not folder.is_relative_to(WORK.resolve()):
        p.error("Use a private working directory")
    for value in (args.gpt,args.sovits,args.ref,args.voice):
        if not value.isidentifier():
            p.error("Use local model identifiers")
    ref=args.ref
    obs=next(r for r in json.loads((folder/"evaluation.json").read_bytes())["entries"] if r["source"]==ref)
    text=args.text or obs["actual"]
    tokens=np.load(folder/f"{args.sovits}_{ref}.tokens.npy",allow_pickle=False)
    with np.load(folder/(ref+".npz"),allow_pickle=False) as data:
        profile=data["tone"]
    info=dict(id="gsv:"+args.voice,zh=args.title,en=args.english,group=args.group,order=args.order,
              license="Private local use only",f0=round(obs["f0"],1),reference_clips=1,
              reference_seconds=obs["material_seconds"],reference_sha256=obs["sha256"])
    assemble(args.output or folder/(args.voice+".voma"),folder/(args.gpt+".semantic.onnx"),
             folder/(args.sovits+"_"+ref+".acoustic.onnx"),tokens.tolist(),
             pronounce_ids(text,table()),profile,info)
