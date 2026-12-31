"""Render every voice advertised by the installed catalog, without recording or playback."""
from __future__ import annotations

from pathlib import Path
import argparse
import json
import multiprocessing
import sys
import time
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.evidence import voice_id, save, runtime_id


def main():
    from dot.settings import voices, TTS_HOME
    from dot import voicepack
    from dot.engines import Synthesizer, CUDA
    from dot.speech_text import speech_plan, for_speech
    from dot.library import CUES, native_language
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--retry", action="store_true",help="Recheck only new or failed voices")
    parser.add_argument("--family", help="Recheck a specific family, retaining others in the last full report")
    opt=parser.parse_args()
    keys = voices()
    assert keys.keys() == voices(True).keys()
    packs, rejected = voicepack.scan(TTS_HOME)
    if rejected or not keys or not set(keys).issubset(packs):
        raise RuntimeError("Resolve invalid, missing or conflicting .voma files before testing")
    identities = {k:voice_id(packs[k]) for k in keys}
    build = runtime_id()
    synth = Synthesizer()
    rows = []
    report = ROOT / "reports/catalog.json"
    report.parent.mkdir(exist_ok=True)
    if (opt.retry or opt.family) and report.is_file():
        previous=json.loads(report.read_bytes())
        rows=[r for r in previous["rows"] if r["voice"] in keys and r.get("ok") and
              previous.get("runtime_id")==build and r.get("voice_id")==identities[r["voice"]] and
              r["label"]==keys[r["voice"]] and r.get("language") and
              (not opt.family or not r["voice"].startswith(opt.family+":"))]
    already={r["voice"] for r in rows}
    try:
        def order(voice):
            family, sid = voice.split(":")
            return family, int(sid) if sid.isnumeric() else sid

        current = None
        for k in sorted(keys,key=order):
            if k in already:
                continue
            family = k.partition(":")[0]
            if family != current:
                synth.refresh_voices()
                synth.engines.clear()
                current = family
            lang = native_language(k)
            msg = CUES[lang]
            if lang == "zh":
                msg = "你好，今天想聊些什么？"
            if k in ("kokoro:0","kokoro:1","kokoro:2"):
                msg = "Hello, how are you today?"
            if k == "yue:0":
                msg = "我哋今晚一齊去食飯啦。"
            row = {"voice":k, "label":keys[k], "language":lang, "ok":False, "voice_id":identities[k]}
            try:
                packs[k].verify()
                parts = speech_plan(for_speech(msg),k,hint=lang,preferred=lang,fast=CUDA,cross=True)
                assert parts and all(key==k for _,key,_ in parts)
                t = time.perf_counter()
                waves = []
                for part,voice,lang in parts:
                    x,sr = synth.speak(part,voice,lang=lang)
                    waves.append(x)
                y = np.concatenate(waves)
                row.update(ms=round((time.perf_counter()-t)*1e3,1),sample_rate=sr,
                           seconds=round(len(y)/sr,3),peak=round(float(np.abs(y).max()),3),
                           rms=round(float(np.mean(y*y)**.5),4))
                row["ok"] = bool(np.isfinite(y).all() and .3<row["seconds"]<12 and
                                 .01<row["peak"]<=1.0 and row["rms"]>.001)
            except Exception as e:
                row["error"]=str(e)[:180]
            rows.append(row)
            if not row["ok"]:
                print("Check",k,row,flush=True)
            if len(rows)%15==0 or len(rows)==len(keys) or opt.retry or opt.family:
                print("Generated", len(rows),"/",len(keys),flush=True)
                save(report, {"runtime_id":build,"cuda":CUDA,"rows":rows})
        if runtime_id()!=build:
            raise RuntimeError("Runtime files changed during the test. Run the catalog check again.")
        print("Passed",sum(r["ok"] for r in rows),"/",len(keys))
        return int(not all(r["ok"] for r in rows))
    finally:
        if synth.converter:
            synth.converter.close()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main())
