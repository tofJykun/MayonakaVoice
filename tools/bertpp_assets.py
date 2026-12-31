"""Pinned, conversion-only files for BertVITS2pp. No model repository is on the app's import path."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dot.paths import TTS_HOME
from dot.voicepack import checksum

WORK = ROOT/".work/bertpp"
SOURCE = WORK/"upstream"
CLEAN = WORK/"pinned"
BERT = TTS_HOME/"bertvits2pp/ModernBERT-CJE-large"
PINS = json.loads((ROOT/"tools/bertpp-pins.json").read_bytes())


def git_hash(blob):
    return hashlib.sha1(b"blob "+str(len(blob)).encode()+b"\0"+blob).hexdigest()


def get(path, url, limit):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return path
    tmp = path.with_suffix(path.suffix+".part")
    subprocess.run(["curl.exe", "-q", "--proto", "=https", "--proto-redir", "=https", "-fsSL",
                    "--max-filesize", str(limit), "--connect-timeout", "20", "--max-time", "2400",
                    "--retry", "2", "--output", str(tmp), url], check=True)
    return tmp


def check(path, item):
    if path.is_symlink() or path.stat().st_size != item["size"]:
        raise ValueError("Unexpected model file size")
    ok = (checksum(path) == item["sha256"] if "sha256" in item
          else git_hash(path.read_bytes()) == item["git_blob"])
    if not ok:
        raise ValueError("Unexpected file digest "+path.name)
    return path


def prepare(download=False):
    if download:
        rev = PINS["revision"]
        zip_path = WORK/"inference.zip"
        tmp = get(zip_path, "https://codeload.github.com/"+PINS["repo"]+"/zip/"+rev, 42_000_000)
        with zipfile.ZipFile(tmp) as z:
            for name, digest in PINS["source"].items():
                entry = z.getinfo("BertVITS2pp-"+rev+"/"+name)
                if entry.file_size > 10_000_000:
                    raise ValueError("Unexpected file in source distribution")
                body = z.read(entry)
                if git_hash(body) != digest:
                    raise ValueError(name)
                dest = SOURCE/name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(body)
        if tmp != zip_path:
            tmp.rename(zip_path)
        spec = PINS["bert"]
        for name, item in spec["files"].items():
            url = "https://huggingface.co/"+spec["repo"]+"/resolve/"+spec["revision"]+"/"+name
            dest = BERT/name
            tmp = get(dest, url, item["size"])
            check(tmp, item)
            if tmp != dest:
                tmp.rename(dest)
    for name, digest in PINS["source"].items():
        body = (SOURCE/name).read_bytes()
        if git_hash(body) != digest:
            raise ValueError("Unexpected upstream file "+name)
        dest = CLEAN/name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.is_file() or dest.read_bytes() != body:
            dest.write_bytes(body)
    if str(CLEAN) not in sys.path:
        sys.path.insert(0, str(CLEAN))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--download", action="store_true")
    prepare(p.parse_args().download)
    for name, item in PINS["bert"]["files"].items():
        check(BERT/name, item)
    print("Verified acoustic definitions, pronunciation tables and text encoder")
