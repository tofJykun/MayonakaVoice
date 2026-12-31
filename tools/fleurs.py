"""Read bounded, verified prefixes of Google's CC BY 4.0 FLEURS speech evaluation set.

Only --download contacts the repository. No archive member is extracted to disk.
"""
from pathlib import Path
import hashlib
import re
import struct
import subprocess
import sys
import tarfile

import numpy as np


REV = "70bb2e84b976b7e960aa89f1c648e09c59f894dd"
BASE = "https://huggingface.co/datasets/google/fleurs/resolve/" + REV + "/data/"
ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / ".work" / "fleurs"
FILES = {
    "zh": ("cmn_hans_cn", 128, "5734461648f816181d7dab5fc79204b18c4b9bc2cd5138225b25c72d18385d21",
           "bbe7e827ed4203ee417199af7fb04f7c452577e2d4ce50f65485679f08b85a0a"),
    "en": ("en_us", 64, "74c046239374deeb60fa63f258f907388093a32bcaa3140965f70ef05c79f7ca",
           "ad875e56507e96ce9e24988d48d511c4071a618ee113ba12e1494f0970255e70"),
    "ja": ("ja_jp", 24, "5dd9643511437414681ad3f23508596c621cdf78978724a09f1f06fefe9d300b",
           "7b3d464b3bc68c2e58cfc0b878414af8abc2962fd2a52b391c7eaefb72c247d0"),
    "ko": ("ko_kr", 24, "cf2f7c8765f6203e3c46ef620d5e936d3f331b6e8865455557777dd1347517f5",
           "2b155684455c83e3cc0af2d27071c405095151815227a6394c99f963308dd4dd"),
    "yue": ("yue_hant_hk", 24, "09fc75866119abbdd233fe83dcf9d4499bf55b6333dc0106e83639e112dc621c",
            "a1f0562c721287f2fae904c023c561a788fcd17dfc69f1ad404ff6a4ffe586dd")
}


def checked(file, digest, *, url, size=0, download=False):
    if not file.is_file() and download:
        file.parent.mkdir(parents=True, exist_ok=True)
        args = ["curl.exe", "--proto", "=https", "--proto-redir", "=https", "-fsSL",
                "--max-time", "360", "--retry", "2", "--max-filesize", str(size or 2**21)]
        if size:
            args += ["-r", f"0-{size-1}"]
        subprocess.run(args + ["-o", str(file), url], check=True)
    with file.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != digest:
            raise ValueError(f"Unexpected data in {file}")
    return file


def speech(payload):
    if payload[:4] != b"RIFF" or payload[8:12] != b"WAVE":
        raise ValueError("Not a RIFF wave file")
    pos = 12
    fmt = ()
    while pos + 8 <= len(payload):
        key, size = struct.unpack_from("<4sI", payload, pos)
        pos += 8
        if key == b"fmt ":
            fmt = struct.unpack_from("<HHIIHH", payload, pos)
        if key == b"data":
            if fmt != (3, 1, 16000, 64000, 4, 32) or pos + size > len(payload):
                raise ValueError("Expected 16 kHz, mono, float32 audio")
            x = np.frombuffer(payload, dtype="<f4", count=size//4, offset=pos)
            if np.isfinite(x).all():
                return x
        pos += size + (size & 1)
    raise ValueError("Missing or corrupt audio")


def examples(lang, download=False):
    name, mb, meta, audio = FILES[lang]
    base = BASE + name + "/"
    info = checked(DATA / (name+".tsv"), meta, url=base+"test.tsv", download=download)
    arc = checked(DATA / (name+".tar.gz.part"), audio, url=base+"audio/test.tar.gz",
                  size=mb << 20, download=download)
    rows = (s.split("\t") for s in info.read_text(encoding="utf-8").splitlines())
    records = {r[1]: r for r in rows if len(r) == 7}
    # These are intentionally bounded prefixes. The final incomplete member is never used.
    with tarfile.open(arc, mode="r|gz") as archive:
        while True:
            try:
                entry = archive.next()
                if not entry:
                    break
                if not entry.isfile() or not re.fullmatch(r"test/\d+\.wav", entry.name):
                    continue
                row = records.get(entry.name[5:])
                if not row or not 44 < entry.size <= 16_000_000:
                    continue
                payload = archive.extractfile(entry).read()
            except (tarfile.ReadError, EOFError):
                break
            if len(payload) == entry.size:
                yield row[1].removesuffix(".wav"), row[2], speech(payload)


if __name__ == "__main__":
    for key in FILES:
        lengths = [len(text) for _, text, _ in examples(key, "--download" in sys.argv)]
        print(key, len(lengths), "up to 30 characters", sum(n <= 30 for n in lengths), flush=True)
