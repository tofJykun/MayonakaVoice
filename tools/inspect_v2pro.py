"""Read a finalized, supplied ZIP without launching installers or loading pickles.

The listing only reads the central directory. Extraction selects individual
regular files into fresh workspace paths, verifies ZIP CRCs while streaming
and records SHA-256 digests. Non-model content is never installed.
"""
from __future__ import annotations
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import stat
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT/".work/s2"
LIMITS = {".pth":600, ".ckpt":440, ".npy":4, ".txt":2, ".json":2, ".wav":120, ".flac":64, ".onnx":500}
MAGIC = {".pth": (b"PK\x03\x04", b"05\x03\x04", b"06\x03\x04"), ".ckpt": (b"PK\x03\x04",),
         ".wav": (b"RIFF",), ".flac": (b"fLaC",), ".npy": (b"\x93NUMPY",)}


def clean_name(item):
    name = item.filename
    if not item.flag_bits & 0x800:
        try:
            name = name.encode("cp437").decode("gb18030")
        except UnicodeError:
            pass
    return name.replace("\\", "/")


def extract(z, item, stem, dest):
    name = PurePosixPath(clean_name(item))
    suffix = name.suffix.lower()
    mode = (item.external_attr >> 16) & 0xFFFF
    if not re.fullmatch("[a-z0-9_-]{1,52}", stem):
        raise ValueError("Use a short, plain local name")
    if (item.flag_bits & 1 or item.is_dir() or name.is_absolute() or ".." in name.parts
            or ":" in name.as_posix() or (stat.S_IFMT(mode) and not stat.S_ISREG(mode))):
        raise ValueError("Unsupported ZIP entry")
    if not 0 < item.file_size <= LIMITS.get(suffix,0)*1024*1024:
        raise ValueError("Not a supported model, transcript or audio file")
    out = dest / (stem+suffix)
    if out.exists():
        raise FileExistsError(out)
    dest.mkdir(exist_ok=True, parents=True)
    digest = hashlib.sha256()
    written = 0
    tmp = None
    try:
        with z.open(item) as src, tempfile.NamedTemporaryFile(dir=dest, delete=False) as dst:
            tmp = Path(dst.name)
            while block := src.read(512*1024):
                if not written and suffix in MAGIC and not block.startswith(MAGIC[suffix]):
                    raise ValueError("Signature does not match the selected file format")
                written += len(block)
                if written > item.file_size:
                    raise ValueError("Unexpected decompressed size")
                digest.update(block)
                dst.write(block)
        if written != item.file_size:
            raise ValueError("Truncated member")
        tmp.rename(out)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
    return {"name":out.name,"size":written,"sha256":digest.hexdigest(),"crc":f"{item.CRC:08x}"}


def inspect(path, dest, selected=None):
    if path.suffix.lower() != ".zip" or not zipfile.is_zipfile(path):
        raise ValueError("Select a complete ZIP only")
    with zipfile.ZipFile(path) as z:
        items = z.infolist()
        if len(items)>80000:
            raise ValueError("Too many entries in the archive")
        index = [{"id":i,"name":clean_name(v),"size":v.file_size,"encrypted":bool(v.flag_bits & 1)}
                 for i,v in enumerate(items) if not v.is_dir()]
        dest.mkdir(exist_ok=True, parents=True)
        (dest/"index.json").write_text(json.dumps(index,ensure_ascii=False,indent=2),encoding="utf8")
        print("Files:",len(index),"by type:",Counter(PurePosixPath(a["name"]).suffix.lower() for a in index).most_common(15))
        if selected:
            for ordinal, stem in selected.items():
                if not 0<=ordinal<len(items):
                    raise ValueError("Invalid entry number")
                entry = extract(z,items[ordinal],stem,dest)
                (dest/(stem+".receipt.json")).write_text(json.dumps(entry,indent=2),encoding="utf8")
                print(entry)
        else:
            for row in [a for a in index if PurePosixPath(a["name"]).suffix.lower() in LIMITS][:20]:
                print(row["id"],row["size"],row["name"][:140])
        return index


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive",type=Path)
    p.add_argument("--folder",default="ling")
    p.add_argument("--take",nargs="*",default=[],help="Entry number=local_stem")
    args=p.parse_args()
    if not re.fullmatch("[a-z0-9_-]{1,48}",args.folder):
        p.error("invalid folder")
    inspect(args.archive,WORK/args.folder,{int(n):s for n,s in [t.split("=",1) for t in args.take]})
