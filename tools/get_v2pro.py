"""Install pinned support models for offline GPT-SoVITS v2Pro conversion.

Does not download voice samples or third-party programs. The standard runtime
does not need these export tools. Existing files are always verified in place.
"""
from pathlib import Path
from hashlib import file_digest
import argparse
import os
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dot.paths import TTS_HOME

PROJECT = "mikv39/gpt-sovits-onnx-custom"
REV = "1005409ec4739470fe15579506359cdce83450c4"
BASE = f"https://huggingface.co/{PROJECT}/resolve/{REV}/V2Pro-quality/"
MODELS = {
    "vits_non_streaming.onnx": (498767, "68d77d634fe2fa59a8cbe0991ef5591be5836b9e28eb06c731f4673ef2c651e6"),
    "ssl.onnx": (198579274, "a0e8c95dc73860a9bbd41044eef8f09dfaf69194cdbee96705d75bb8849d9365"),
    "sv.onnx": (144874308, "35446f581b3051d9f1f44cdabee2eac787f69b6cd741842ddebd51ca22e67979"),
    "vits_ref.onnx": (43252244, "b254951541e7031a41cb371db203e001c92ce4e40544e9b7f1917cd587501cde"),
    "vits_shared.data": (144844800, "9dc497514a36ab390fa02196509cfedda3a92f46ab271718ebd116ffe6544147"),
    "t2s_encoder.onnx": (3944217, "61ff8aeecce95fd539c7137726684fd92b1437e59a596277f666b91d38565629"),
    "t2s_fs_decoder.onnx": (10880232, "8431d74cfd94f0048a8b4de4aa284496d1beacc98a87730525b0ed15f09c9565"),
    "t2s_s_decoder.onnx": (8958253, "47afe7046501ed4c21af165267a7d78f73b8e9263500b2a56450aa93a0864dcd"),
    "t2s_shared.data": (153094144, "cdf272ec3c0cc8c71b9aeb7835192d3bbb9212286d962ca959da8d64971b10aa"),
    "bert.onnx": (368249668, "f4c6403c4d7f34f9111fac2bc783359f3395442a2b728da9f0358bfbc6260097"),
}
HOME = TTS_HOME / "sovits-v2pro"


def check(path, name):
    size, expected = MODELS[name]
    if path.stat().st_size != size:
        raise ValueError("Unexpected size for "+name)
    with path.open("rb") as stream:
        if file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError("Unexpected checksum for "+name)
    return path


def get(name):
    if name not in MODELS:
        raise ValueError("Unknown asset")
    target = HOME / name
    if not target.exists():
        HOME.mkdir(exist_ok=True)
        temp = HOME / (name+".part")
        print("Fetching", name, flush=True)
        if not temp.is_file() or temp.stat().st_size < MODELS[name][0]:
            subprocess.run(["curl.exe", "-q", "--proto", "=https", "--proto-redir", "=https", "-fsSL",
                            "--retry", "3", "--connect-timeout", "22", "--max-time", "900",
                            "--max-filesize", str(MODELS[name][0]), "-C", "-", "-o", str(temp),
                            BASE+name+"?download=true"], check=True)
        check(temp, name).rename(target)
    check(target, name)
    print("Verified", name, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", choices=sorted(MODELS), nargs="+")
    for name in parser.parse_args().files:
        get(name)
