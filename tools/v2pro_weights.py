"""Read a user-supplied v2Pro checkpoint strictly as CPU tensors during conversion."""
from __future__ import annotations
from pathlib import Path
import hashlib
import shutil
import json
import argparse
import sys
import zipfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from dot.runtime import available_commit_mib, available_physical_mib


class Hyperparameters:
    """Inert data-only replacement. No methods or modules from the source ZIP."""


def plain(data):
    if type(data) is Hyperparameters:
        data=vars(data)
    if isinstance(data,dict):
        return {k:plain(v) for k,v in data.items()}
    if isinstance(data,(tuple,list)):
        return [plain(v) for v in data]
    return data


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def prepared(path):
    # See RVC-Boss GPT-SoVITS process_ckpt.my_save2. These two bytes are the
    # official version marker on an ordinary Torch ZIP. Never touch the source.
    path=Path(path)
    if path.suffix.lower() not in (".pth",".ckpt") or not 1000000<path.stat().st_size<650*1024**2:
        raise ValueError("Only a v2Pro Torch checkpoint can be converted")
    with path.open("rb") as f:
        sig=f.read(4)
    if sig==b"05\x03\x04":
        dest=ROOT/".work"/"s2"/"torch"/(sha(path)+".pt")
        dest.parent.mkdir(exist_ok=True,parents=True)
        if not dest.exists():
            temp=dest.with_suffix(".part")
            with path.open("rb") as src, temp.open("wb") as dst:
                dst.write(b"PK")
                src.seek(2)
                shutil.copyfileobj(src,dst,2**20)
            temp.rename(dest)
        if dest.stat().st_size!=path.stat().st_size:
            raise ValueError("Incomplete local conversion")
        with dest.open("rb") as f:
            if f.read(2)!=b"PK":
                raise ValueError("Incorrect generated container")
            digest=hashlib.sha256(b"05")
            for block in iter(lambda:f.read(2**20),b""):
                digest.update(block)
        if digest.hexdigest()!=dest.stem:
            raise ValueError("Modified local conversion")
        path=dest
    elif sig!=b"PK\x03\x04":
        raise ValueError("Unsupported format, expected a v2Pro model or GPT tensor ZIP")
    with zipfile.ZipFile(path) as z:
        files=z.infolist()
        if not 2<len(files)<8000 or sum(i.file_size for i in files)>700*1024**2:
            raise ValueError("Unexpected model archive layout")
        if any(i.flag_bits&1 or i.compress_type != zipfile.ZIP_STORED for i in files):
            raise ValueError("A standard uncompressed Torch archive is required")
        if any("/code/" in f.filename or f.filename.endswith("/constants.pkl") for f in files):
            raise ValueError("Scripted modules cannot be loaded")
    return path


def load(path):
    if available_commit_mib()<2400 or available_physical_mib()<660:
        raise MemoryError("Wait for other applications to release memory")
    import torch
    location=prepared(path)
    unknown=torch.serialization.get_unsafe_globals_in_checkpoint(location)
    if set(unknown)-{"utils.HParams"}:
        raise ValueError(f"Nonstandard object types in tensor archive: {unknown[:5]}")
    with torch.serialization.safe_globals([(Hyperparameters,"utils.HParams")]):
        doc=torch.load(location,weights_only=True,mmap=True,map_location="cpu")
    doc["config"]=plain(doc.get("config",{}))
    weights=doc.get("weight")
    if not isinstance(weights,dict) or not 20<len(weights)<6000:
        raise ValueError("Missing tensor dictionary")
    if not all(isinstance(k,str) and isinstance(v,torch.Tensor) and v.device.type=="cpu"
               and v.numel()<100000000 and v.ndim<=5 for k,v in weights.items()):
        raise ValueError("Unexpected weight type")
    if sum(v.numel()*v.element_size() for v in weights.values())>700*1024**2:
        raise ValueError("Unexpected tensor sizes")
    return doc


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("checkpoints",nargs="+",type=Path)
    args=cli.parse_args()
    for path in args.checkpoints:
        model=load(path)
        w=model["weight"]
        cfg=model.get("config",{})
        summary={"sha256":sha(path),"info":str(model.get("info",""))[:100],
                 "model":cfg.get("model",{}),"shapes":{k:list(v.shape) for k,v in w.items()}}
        folder=ROOT/".work/s2"
        folder.mkdir(parents=True,exist_ok=True)
        (folder/(path.stem+"-shapes.json")).write_text(json.dumps(summary,indent=1,default=str),encoding="utf8")
        print(path.name,summary["info"],len(w),list(w)[:3],list(w)[-3:])
        print(str(summary["model"])[:680])
        del model,w
