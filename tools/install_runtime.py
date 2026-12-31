"""Check or install the isolated Windows speech plugins. Does not modify system Python or PATH."""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

BASE = Path(__file__).resolve().parents[1]
HOME = Path("D:/SherpaONNX-TTS")
GPU = HOME / "cuda"
WHEEL = ("https://huggingface.co/csukuangfj2/sherpa-onnx-wheels/resolve/"
         "63545007a15c5416af8f14995267b2db892b2235/cuda/2.0.4/"
         "sherpa_onnx-2.0.4+cuda12.cudnn9-cp311-cp311-win_amd64.whl"
         "#sha256=228c5ab4e9eb62a2a2aefebecda4d073ce1f5fa6b32aa6c075a2e3d00c47593e")
NVIDIA = {
    "cuda_runtime": ("nvidia-cuda-runtime-cu12==12.9.79", "cudart64_12.dll"),
    "cublas": ("nvidia-cublas-cu12==12.9.2.10", "cublas64_12.dll"),
    "cufft": ("nvidia-cufft-cu12==11.4.1.4", "cufft64_11.dll"),
    "cuda_nvrtc": ("nvidia-cuda-nvrtc-cu12==12.9.86", "nvrtc64_120_0.dll"),
    "cudnn": ("nvidia-cudnn-cu12==9.26.0.51", "cudnn64_9.dll"),
}
JAPANESE = ["pykakasi==2.3.0", "jaconv==0.5.0", "deprecated==1.3.1", "wrapt==2.5.2"]
CANTONESE = ["ToJyutping==3.2.1"]


def missing(skip_cuda=False):
    if not (HOME / "japanese/pykakasi/__init__.py").is_file():
        yield "japanese", JAPANESE
    if not (HOME / "cantonese/ToJyutping/__init__.py").is_file():
        yield "cantonese", CANTONESE
    if not (HOME / "cantonese/phonetic-lexicon.txt").is_file():
        yield "cantonese-dict", []
    if skip_cuda:
        return
    if not (GPU / "sherpa_onnx/lib/onnxruntime_providers_cuda.dll").is_file():
        yield "sherpa", [WHEEL]
    for folder, (spec, filename) in NVIDIA.items():
        if not (GPU / "nvidia" / folder / "bin" / filename).is_file():
            yield folder, [spec]


def install(name, requirements):
    if name == "cantonese-dict":
        sys.path.insert(0, str(BASE))
        from dot.cantonese import prepare
        prepare(HOME)
        print("Prepared Cantonese pronunciation dictionary")
        return
    (BASE / ".work/tmp").mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=BASE / ".work/tmp") as tmp:
        stage = Path(tmp) / "packages"
        env = os.environ.copy()
        env["TEMP"] = env["TMP"] = tmp
        subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
            "--no-cache-dir", "--no-deps", "--only-binary=:all:", "--target", str(stage),
            *requirements], check=True, env=env)
        if name in NVIDIA:
            target = GPU / "nvidia" / name
            sources = [(stage/"nvidia"/name/"bin", target/"bin")]
            sources += [(d, target/d.name) for d in stage.glob("*.dist-info")]
        else:
            target = HOME / name if name in ("japanese","cantonese") else GPU if name=="sherpa" else GPU/name
            sources = [(p,target/p.name) for p in stage.iterdir() if p.name not in ("bin","Scripts","__pycache__")]
        copies = []
        for src, dst in sources:
            if not src.exists():
                raise RuntimeError(f"Downloaded package is missing {src.name}")
            for old in src.rglob("*") if src.is_dir() else [src]:
                if old.is_file():
                    new = dst/old.relative_to(src) if src.is_dir() else dst
                    if new.exists():
                        if checksum(old) != checksum(new):
                            raise FileExistsError(f"Different file already installed. Left untouched: {new}")
                        continue
                    copies.append((old,new))
        for old, new in copies:
            new.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(old,new)
        print("Installed", name, "in", target)


def checksum(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").digest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install",action="store_true",help="Install missing components")
    parser.add_argument("--cpu",action="store_true",help="Skip NVIDIA components")
    args = parser.parse_args()
    if not sys.platform.startswith("win") or sys.version_info[:2] != (3,11) or sys.maxsize < 2**32:
        raise RuntimeError("Requires Windows and x64 Python 3.11")
    for name, items in missing(args.cpu):
        if args.install:
            install(name, items)
        else:
            print("Missing", name)
    if list(missing(args.cpu)):
        return 1
    print("Speech plugins are present", HOME)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
