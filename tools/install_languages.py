"""Pinned language assets and plugins. No global Python or PATH changes."""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
from pathlib import Path
import subprocess
import sys
from install_models import ASR, TTS

PLUS = "ayousanz/piper-plus-base/resolve/3620ed788667cb76f08bd6cf2db8152c1f4c8bd1/releases/zs-v1/"
KOR = "Xenova/mms-tts-kor/resolve/76e23d9c3552b7b29a1074d664e6a1337d3e24ef/"
ARTIFACTS = {
    "hectorandac/laura-tts-small/resolve/11f7c5b4038ef234c32be4829e5f1d595bd763ae/": ("laura", {
        "model.onnx": "ec0341f5e3dd330fdee9fea519a3dcf0282dddd8a5882050161519322ea667ce",
        "config.json": "7e61a42a89556b8de38af7b96fa1832fdc99f79af3a91f35b2b62af4979815c2",
    }),
    PLUS: ("piper-plus", {
        "README.md": "0c8861e63a979ffc80c3eec78a8e7ea78d174db53a6321ab09ff85b3d8b5847a",
        "NOTICE.md": "0dc3a773a225b968121a8f22e54110f88b48e9e2e166266e1d3efca26b120d3e",
        "base.onnx.json": "d085681edaa5029c54ea8329f3f23ed347ba46ca15cd80e766de9a6a643dafc0",
        "manifest.json": "a0bade99f88263e1a6124af23cbfa6fa51695e2ec89571fc61e5f0c8d718a2a2",
        "base.onnx": "e9860701a941db02149c7cfbe19cfb578c235c5e25020f1f592131d9b3b30f84",
        "campplus.onnx": "a6ac6a63997761ae2997373e2ee1c47040854b4b759ea41ec48e4e42df0f4d73",
        "licenses/CAMPP-APACHE-2.0.txt": "1eb85fc97224598dad1852b5d6483bbcf0aa8608790dcc657a5a2a761ae9c8c6",
        "licenses/MIT.txt": "76ba36eda217be072bfd1cf0855b8c705bbdcaaec49e1b2e0ca081e89165159a",
    }),
    KOR: ("mms-kor", {
        "config.json": "54ec35d1f881ca3b5dd05c59a82aea7a0038ca3c54ff82bd94a8ea28f03c101a",
        "tokenizer_config.json": "6bd7367aaf4229448354ea8becb4876d9b3519e211cb48b5bb2f91d17ed952c3",
        "vocab.json": "a461432d188b5f4b2246db4a795fb4561b547a3d4494f5881d8b207112ae113e",
        "onnx/model.onnx": "b69661b664b6b0973180ebea9885407212a01ee4d99be739329383f795d56a7c",
    }),
}
TOOLS = TTS / "phonetics"
PLUGINS = {
    TOOLS: ["piper-tts==1.9.3", "piper-plus-g2p==0.4.0"],
    TOOLS / "fbank": ["kaldi-native-fbank==1.24.0"],
    TOOLS / "openjtalk": ["pyopenjtalk-plus==0.4.1.post11"],
    TOOLS / "jpdeps": ["annotated-types==0.9.0", "pydantic==2.14.4", "pydantic-core==2.50.5",
                       "sudachidict-core==20261015", "sudachipy==0.7.0", "typing-extensions==4.16.0",
                       "typing-inspection==0.4.5"],
    TOOLS / "korean": ["regex==2026.12.31", "uroman==1.3.1.1"],
    ASR / "wake": ["pypinyin==0.56.0"],
}


def files():
    for repo, (folder, entries) in ARTIFACTS.items():
        for key, digest in entries.items():
            path = TTS / folder / (Path(key).name if folder == "mms-kor" else key)
            yield "https://huggingface.co/" + repo + key, path, digest


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def download(item):
    url, path, digest = item
    if not path.is_file():
        path.parent.mkdir(exist_ok=True, parents=True)
        tmp = path.with_suffix(path.suffix + ".part")
        subprocess.run(["curl.exe", "-fsSL", "--proto", "=https", "--proto-redir", "=https", "--retry", "4",
                        "--max-time", "1200", "-o", str(tmp), url], check=True)
        if sha(tmp) != digest:
            raise ValueError(f"Bad download: {path.name}")
        tmp.replace(path)
    if sha(path) != digest:
        raise ValueError(f"Unexpected file: {path}")
    print("Verified", path, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify", action="store_true")
    options = parser.parse_args()
    if not options.verify:
        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            list(pool.map(download, files()))
    for url, path, digest in files():
        if sha(path) != digest:
            raise ValueError(path)
    for root, packages in PLUGINS.items():
        missing = [p for p in packages if not
                   (root / (p.split("==")[0].replace("-", "_") + "-" + p.split("==")[1] + ".dist-info")).exists()]
        if not missing:
            continue
        if options.verify:
            raise ValueError(f"Missing in {root}: {missing}")
        subprocess.run([sys.executable, "-m", "pip", "install", "--no-deps", "--no-cache-dir", "--only-binary=:all:",
                        "--disable-pip-version-check", "--target", str(root), *missing], check=True)
    print("Verified language assets and native plugins")
