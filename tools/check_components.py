"""Verify the frozen component pins, or exercise the same installer in a private empty test tree."""
import argparse
from pathlib import Path
import sys
import time
import json

root = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
from dot import components, paths


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install-test",action="store_true")
    parser.add_argument("--only", choices=["gpu","languages"])
    parser.add_argument("--retain-archives", action="store_true")
    opt=parser.parse_args()
    base = root/".work/component-trial/Runtime/SherpaONNX-TTS" if opt.install_test else paths.TTS_HOME
    categories = [opt.only] if opt.only else ["gpu","languages"]
    selected = [p for p in components.catalog() if p["category"] in categories]
    start=time.monotonic()
    last=0
    def progress(name,done,total,stage):
        nonlocal last
        now=time.monotonic()
        if now-last>10 or stage=="installed":
            print(f"{now-start:.0f}s {name} {stage} {done/1e6:.0f}/{total/1e6:.0f}MB",flush=True)
            last=now
    errors=[]
    if opt.install_test:
        if not base.resolve().is_relative_to(root/".work"):
            raise ValueError(base)
        base.mkdir(parents=True,exist_ok=True)
        for package in components.missing(base,categories,hashes=True):
            try:
                components.install(base,[package],notify=progress,save_cache=opt.retain_archives)
            except Exception as e:
                errors.append([package["key"],str(e)])
                print(package["key"],str(e),flush=True)
    incomplete=components.missing(base,categories,hashes=True)
    report=dict(test_install=opt.install_test, categories=categories, total=len(selected),
                missing=[p["key"] for p in incomplete],errors=errors,seconds=round(time.monotonic()-start,1),
                download_bytes=sum(p["bytes"] for p in selected),verified_files=sum(len(p["files"]) for p in selected if p not in incomplete))
    title=("trial" if opt.install_test else "local")+"-"+(opt.only or "all")
    (root/".work"/("components-"+title+".json")).write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps(report),flush=True)
    if incomplete or errors:
        raise SystemExit(1)


if __name__=="__main__":
    main()
