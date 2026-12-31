"""Fetch the selected upstream GPT-SoVITS checkpoints by revision and verify each file."""
import argparse
from pathlib import Path
import subprocess
import hashlib
import json
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from dot.paths import TTS_HOME

MANIFEST=json.loads((ROOT/"tools/gsv-pins.json").read_bytes())
URL="https://huggingface.co/"+MANIFEST["repo"]+"/resolve/"+MANIFEST["revision"]+"/"
HOME=TTS_HOME/"gpt-sovits"/"pretrained"


def verify(path,item):
    if path.stat().st_size!=item["size"]:
        raise ValueError("Unexpected size: "+path.name)
    if "sha256" in item:
        with path.open("rb") as stream:
            if hashlib.file_digest(stream,"sha256").hexdigest()!=item["sha256"]:
                raise ValueError("LFS hash mismatch: "+path.name)
    else:
        blob=path.read_bytes()
        if hashlib.sha1(b"blob "+str(len(blob)).encode()+b"\0"+blob).hexdigest()!=item["git_blob"]:
            raise ValueError("Git blob mismatch: "+path.name)
    return path


def get(name):
    if name not in MANIFEST["files"]:
        raise ValueError("Asset not pinned")
    item=MANIFEST["files"][name]
    path=HOME/name
    if not path.resolve().is_relative_to(HOME.resolve()):
        raise ValueError("Invalid model path")
    if not path.exists():
        path.parent.mkdir(exist_ok=True,parents=True)
        part=path.with_name(path.name+".part")
        print("Fetch",name,item["size"],flush=True)
        if not part.is_file() or part.stat().st_size<item["size"]:
            subprocess.run(["curl.exe","-q","--proto","=https","--proto-redir","=https","-fsSL",
                             "--max-filesize",str(item["size"]),"--max-time","1200","--connect-timeout","30",
                             "--retry","4","-C","-","-o",str(part),URL+name+"?download=true"],check=True)
        verify(part,item).rename(path)
    verify(path,item)
    print("Verified",name,flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("names",nargs="*")
    args=parser.parse_args()
    todo=args.names or list(MANIFEST["files"])
    failed=[]
    for name in todo:
        try:
            get(name)
        except (OSError,ValueError,subprocess.CalledProcessError) as exc:
            print("Failed",name,str(exc)[:100],flush=True)
            failed.append(name)
    if failed:
        raise SystemExit(1)
