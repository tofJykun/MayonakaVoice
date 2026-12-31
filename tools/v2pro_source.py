"""Set up the minimal, pinned RVC-Boss MIT inference definitions used at export time.

The application and the .voma file carry no executable Python from the ZIP.
The source checkout is kept separate from every user-supplied voice file.
"""
from __future__ import annotations
import argparse
import hashlib
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT/".work/s2"
SOURCE = WORK/"upstream/gpt"
CLEAN = WORK/"verified_modules"
REV = "6d51ffceafbf240145619af4c92408a6e54b7924"
RAW = f"https://raw.githubusercontent.com/RVC-Boss/GPT-SoVITS/{REV}/"
PINS = {
    "LICENSE":"8a064eada186601fc602e45feef61c6abb62246d5ae9c3764dd1fc92d946c3c6",
    "module/modules.py":"1d501146e0e736d7a4aad552f5311cb37d1f1cf3ed6f95138225aa4a08e75933",
    "module/commons.py":"f1255895385b1655e4afa5d01cf51d5e09e6c31ebb9d4d6726594a9b5af4883c",
    "module/attentions_onnx.py":"d63ccb69827d74f00eef6676a192775241ad491655599ee8db7e7a09b42e0990",
    "module/models_onnx.py":"777a0281e8fa38a642526a4db0d049437e5c984915e7b9c8e6197916f41d72eb",
    "text/symbols2.py":"160f85789ae647bdfd1e5b15daa83f81d6d903dea22dcb131a8cd96894e19626",
    "text/opencpop-strict.txt":"d66bbb1380a8ebf17d7ace5bf4b459f3728a469eea2aaeae2aeb3969b88223ff",
}


def prepare(download=False):
    for path, digest in PINS.items():
        key = path if path=="LICENSE" else "GPT_SoVITS/"+path
        local = SOURCE/key
        if not local.exists() and download:
            local.parent.mkdir(parents=True,exist_ok=True)
            subprocess.run(["curl.exe","-q","-fsS","--proto","=https","--max-time","60","--retry","2",
                            "--max-filesize","800000","--output",str(local),RAW+key],check=True)
        data = local.read_bytes()
        if hashlib.sha256(data).hexdigest()!=digest:
            raise ValueError("Upstream file does not match pinned version: "+key)
        if path.endswith(".py"):
            # Only the v2Pro forward path is needed. Do not import the training,
            # distributed quantizer or v3 diffusion dependencies.
            source = data.decode("utf8")
            if path == "module/models_onnx.py":
                source = source.split("\nclass DiscriminatorP(")[0]
                omit = ("from f5_tts.", "from module.quantize ", "from text import symbols as ")
                source = "\n".join(line for line in source.splitlines() if not line.startswith(omit))+"\n"
            elif path == "module/modules.py":
                source = "\n".join(line for line in source.splitlines()
                                    if not line.startswith("from module.transforms "))+"\n"
            data = source.encode("utf8")
        out = CLEAN/path
        out.parent.mkdir(parents=True, exist_ok=True)
        if not out.exists() or out.read_bytes()!=data:
            out.write_bytes(data)
    for package in ("module","text"):
        (CLEAN/package/"__init__.py").write_bytes(b"")
    sys.path.insert(0,str(CLEAN))
    return CLEAN


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download",action="store_true")
    print(prepare(parser.parse_args().download))
