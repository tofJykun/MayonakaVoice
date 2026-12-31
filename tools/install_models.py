"""Install the standalone speech packs. No changes to PATH, the registry, or system Python."""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import json
import shutil
import subprocess
import tarfile
from pathlib import Path, PurePosixPath

BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
ASR = Path("D:/SherpaONNX-ASR")
TTS = Path("D:/SherpaONNX-TTS")
PACKS = {
    "theresa": (TTS / "chinese", "tts-models/vits-zh-hf-theresa.tar.bz2",
               120596617, "f337638c49689e1d87135c4e224daa1aacc0109e784b1cf78eafb1b14a1d9e92"),
    "bronya": (TTS / "chinese", "tts-models/vits-zh-hf-bronya.tar.bz2",
               120595102, "e0e5ffd36617f24096cd6de462c640c3b4dc65690f257967e7e02a3202979ecb"),
    "keqing": (TTS / "chinese", "tts-models/vits-zh-hf-keqing.tar.bz2",
               120592220, "1254af0201d730f8d3b94abe421902b3acd7507bd670030149ecb9c6f1a4af38"),
    "abyssinvoker": (TTS / "chinese", "tts-models/vits-zh-hf-abyssinvoker.tar.bz2",
               120579632, "f7e60c40e0451bd68cfa331af339c8920711ed1de506ac92277165e3f76af0a9"),
    "echo": (TTS / "chinese", "tts-models/vits-zh-hf-echo.tar.bz2",
               120559956, "ebfc4d85d92d5dcc5c067a26dd82469f2d6bdcc3d89c0454900f5d8aacd06f77"),
    "zenyatta": (TTS / "chinese", "tts-models/vits-zh-hf-zenyatta.tar.bz2",
               120588994, "f6db01e1874e4747df65a4e7d1ddba6919605d4e3a157c4bd5e42fa31817e4b9"),
    "doom": (TTS / "chinese", "tts-models/vits-zh-hf-doom.tar.bz2",
               120556412, "1487a06d23150d57b14830bb994578cec422a960b8fa5c3d6da2ce971f81c8b8"),
    "fanchen": (TTS / "chinese", "tts-models/vits-zh-hf-fanchen-C.tar.bz2",
                119326431, "523aae3e6cf1bef3c05e2b0105d1ee15d53987a3bb559f78ba84fb7c4f990bd6"),
    "eula": (TTS / "chinese", "tts-models/vits-zh-hf-eula.tar.bz2",
             120562119, "1bfd920c0bdbdfd1e3830566eaabdcc43fb0ce47714a3575a44cd191d1216fbc"),
    "huayan": (TTS / "chinese", "tts-models/vits-piper-zh_CN-huayan-medium.tar.bz2",
               67255926, "dbdfec42b91d9cee31cce9ff4b3e9c305eb6fbf60546d071f7e46273554cce6b"),
    "smartturn": (ASR, "https://huggingface.co/pipecat-ai/smart-turn-v3/resolve/"
                  "f766f81d3cfdf7737ac64aad813d91bbfd56bf93/smart-turn-v3.2-cpu.onnx",
                  8679182, "2bb026316b14a660486a75b1733cd3fbab8c2fd0314dc9af7be49f8cca967e4f"),
    "speaker": (ASR, "speaker-recongition-models/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx",
                28281165, "53cab20ba8f2eb2f6e2d89ecc18e88ef3222169b61b4419cbc13666744a4574b"),
    "cantonese": (TTS, "tts-models/vits-cantonese-hf-xiaomaiiwn.tar.bz2",
                  107995442, "bf3013cd4be34f531b7e514e708d835584dd60c9ad6eaf467ac1402005c04e46"),
    "supertonic": (TTS, "tts-models/sherpa-onnx-supertonic-3-tts-int8-2026-05-11.tar.bz2",
                   128774318, "82fa96f91c4ef8abaae3a14a3f4153facf88bed821d1f7331cec2700f432c427"),
    "sensevoice25": (ASR, "asr-models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09.tar.bz2",
                     165783878, "7305f7905bfcf77fa0b39388a313f3da35c68d971661a65475b56fb2162c8e63"),
    "paraformer": (ASR, "asr-models/sherpa-onnx-paraformer-zh-int8-2025-10-07.tar.bz2",
                   228262632, "a071ee5419e14adb34d7f970ab98105a45e6608018b168f023ca2e4810744abe"),
    "xasr": (ASR, "asr-models/sherpa-onnx-x-asr-zipformer-transducer-zh-en-punct-int8-2026-06-03.tar.bz2",
             136396739, "5d02c36d7b44e886b7c8f0d8e051f8713acab96c264bb6ef9e718be39a6a2224"),
    "sensevoice": (ASR, "asr-models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2",
                   163002883, "7d1efa2138a65b0b488df37f8b89e3d91a60676e416f515b952358d83dfd347e"),
    "silero": (ASR, "asr-models/silero_vad.onnx",
               643854, "9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6"),
    "kokoro": (TTS, "tts-models/kokoro-multi-lang-v1_1.tar.bz2",
               364828737, "6875844c082121da6e448dcb1e7f22f579042589e48611907a7d4913e88bed62"),
    "melo": (TTS, "tts-models/vits-melo-tts-zh_en.tar.bz2",
             167218472, "826530766943389dad1512371db97997f51676922039268178105d79b5db8217"),
}


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def install(key):
    root, url, size, digest = PACKS[key]
    if not url.startswith("https://"):
        url = BASE + url
    root.mkdir(exist_ok=True, parents=True)
    path = root / url.split("/")[-1]
    partial = path.with_suffix(path.suffix + ".part")
    stamp = root / (key + ".json")
    if stamp.exists():
        info = json.loads(stamp.read_text(encoding="utf-8"))
        if info["sha256"] == digest and all((root / k).is_file() and sha(root / k) == v
                                             for k, v in info["files"].items()):
            print("Verified", key, root, flush=True)
            return
    if not path.exists():
        print("Downloading", url, flush=True)
        if not partial.exists() or partial.stat().st_size != size:
            subprocess.run(["curl.exe", "-fsSL", "--retry", "4", "--connect-timeout", "25",
                            "--max-time", "1200", "--proto", "=https", "--proto-redir", "=https",
                            "--output", str(partial), url], check=True)
        if partial.stat().st_size != size or sha(partial) != digest:
            partial.unlink(missing_ok=True)
            raise ValueError(f"Download failed validation: {url}")
        partial.replace(path)
    if sha(path) != digest:
        raise ValueError(f"Unexpected file, leaving it untouched: {path}")
    files = [path]
    if path.suffix == ".bz2":
        files = []
        with tarfile.open(path, "r|bz2") as archive:
            for obj in archive:
                rel = PurePosixPath(obj.name)
                if obj.isdir():
                    continue
                if (not obj.isfile() or rel.is_absolute() or ".." in rel.parts
                        or "\\" in obj.name or ":" in obj.name
                        or not (root / rel).resolve().is_relative_to(root.resolve())):
                    raise ValueError(f"Unexpected archive entry {obj.name}")
                dest = root / rel
                dest.parent.mkdir(exist_ok=True, parents=True)
                temp = dest.with_suffix(dest.suffix + ".installing")
                with archive.extractfile(obj) as src, temp.open("wb") as out:
                    shutil.copyfileobj(src, out, length=1024*1024)
                temp.replace(dest)
                files.append(dest)
    meta = {"url": url, "sha256": digest, "files": {str(p.relative_to(root)): sha(p) for p in files}}
    stamp.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    if path.suffix == ".bz2":
        path.unlink()
    print("Installed", key, len(files), "files at", root, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("packs", nargs="*", default=list(PACKS))
    with cf.ThreadPoolExecutor(3) as pool:
        list(pool.map(install, parser.parse_args().packs))
