"""Bundle all inference graphs and lexical data into a standalone .voma file."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.bertpp_assets import prepare, check, WORK, BERT, CLEAN, PINS
from dot import voicepack as vp
from dot.paths import TTS_HOME


def lexicon():
    prepare()
    from tokenizer.gpt_sovits_tokenizer.text.symbols import symbols
    if len(symbols) != 735 or symbols[-3:] != ["sop","eop","blank"]:
        raise ValueError("Unknown vocabulary")
    ids = {symbol:i for i,symbol in enumerate(symbols)}
    resources = CLEAN/"tokenizer/gpt_sovits_tokenizer/resources"
    english = json.loads((resources/"en/engdict_cache.json").read_bytes())
    words = {}
    for text, variants in english.items():
        if not re.fullmatch("[a-z][a-z'-]{0,49}", text) or not variants:
            continue
        if all(phone in ids for phone in variants[0]) and 0 < len(variants[0]) <= 50:
            words[text] = "".join(chr(256+ids[phone]) for phone in variants[0])
    if not 110000 < len(words) < 160000:
        raise ValueError("Incomplete pronunciation lexicon")
    syllables = {key:ids[key] for key in ".,!?"}
    for line in (resources/"zh/opencpop-strict.txt").read_text(encoding="utf8").splitlines():
        if line.strip():
            word, consonant, vowel = line.split()
            syllables[word] = [ids[consonant]]+[ids[vowel+str(t)] for t in range(1,6)]
    path = check(BERT/"tokenizer.json", PINS["bert"]["files"]["tokenizer.json"])
    vocabulary = json.loads(path.read_bytes())["model"]["vocab"]
    data = dict(symbols=ids, words=words, syllables=syllables, vocab=vocabulary)
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf8")
    if len(payload)>10*1024**2:
        raise ValueError("Unexpected dictionary size")
    target = WORK/"pronunciations.z"
    target.write_bytes(zlib.compress(payload, 7))
    print("Lexicon",len(words),"words",len(payload),"bytes",flush=True)
    return target


def pack(name, source, zh, en, lang, f0, backup_key, order, group):
    if not name.isidentifier() or not name.isascii():
        raise ValueError("Use an ASCII model name")
    digest = PINS["finetuned"]["files"][source+".pt"]["sha256"]
    parts = (lexicon(), WORK/"modern.int8.onnx", WORK/(name+".duration.onnx"), WORK/(name+".decoder.onnx"))
    for graph in parts[1:]:
        record = json.loads(graph.with_suffix(".json").read_bytes())
        if (vp.checksum(graph) != record["sha256"]
                or graph != parts[1] and record["checkpoint"] != digest):
            raise ValueError("Unverified export "+graph.name)
    label = " · BertVITS2pp"
    meta = dict(id="bvp:"+name, zh=zh+label, en=en+label, lang=lang, kind="bvp", order=order,
                group=group, sample_rate=44100, architecture="BertVITS2pp", f0=f0, approx=True,
                license="CC BY-NC-SA 4.0 · Check underlying rights · Local use only",
                origin="https://huggingface.co/"+PINS["finetuned"]["repo"],
                revision=PINS["finetuned"]["revision"], original_sha256=digest,
                upstream_notice=(CLEAN/"LICENSE").read_text(encoding="utf8"))
    profile = vp.get(TTS_HOME, backup_key).vector() if backup_key else None
    target = WORK/("bvp_"+name+".voma")
    data = vp.write(target,meta,model=parts,vector=profile,replace=target.exists())
    print("Verified",data.key,target.stat().st_size,vp.checksum(data.verify()),flush=True)


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("name","source","zh","en","lang"):
        p.add_argument("--"+key, required=True)
    p.add_argument("--f0",type=int,required=True)
    p.add_argument("--order",type=int,default=25)
    p.add_argument("--group",default="character")
    p.add_argument("--backup-key")
    pack(**vars(p.parse_args()))
