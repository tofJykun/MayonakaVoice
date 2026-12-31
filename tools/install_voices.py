"""Download pinned, individually verified RVC assets. No third-party executable is run."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
from pathlib import Path
import shutil
import subprocess
from zipfile import ZipFile
import sys

ROOT = Path("D:/SherpaONNX-TTS/rvc")
ASSETS = {
    "tianyi": ("kouylty/RVC-luotianyi-speech-and-song", "65dd8fa0852138fd43a78b6e17d6271f1069f04f",
               "luotianyi_speech_v1.pth", "70ec0f240c5c87cf002cf2c07195cef13a332cd9ce919c72b20fb7b2edfe93aa"),
    "miku": ("aple/HatsuneMikuRVC", "781194746498a5f997a7135541531a915358fdcd",
             "miku_default_rvc.zip", "0bcd99747c895e3bb5c22a78a106947f81aa1dcb91bea33df9274df1f11a2e1a"),
    "miku_soft": ("aple/HatsuneMikuRVC", "781194746498a5f997a7135541531a915358fdcd",
                  "miku_mellow_rvc.zip", "47c6cf5b5f2676e68c09b8876850f33343369c36dfc2714d0a747ba792bbc6b2"),
    "teto": ("SinsuSquid/Kasane-Teto-UTAU-RVC-v2", "a5a88e3b988486d9778c97a8017ea6bd28412759",
             "KasaneTeto.pth", "33d9e22aab50840c3ff6f591da994be243ef8010a0da4213acec5a7aadd7bd39"),
    "mambo": ("juzi45/RVC_Matikanetannhauser", "6ad8bb70e8cbdec555821383ea5a1b69036ca15d",
              "uma-Matikane_Tannhauser.pth", "305ca8238d2d8cecdcf19812f4c85c1c622e8a190af0199ee05d2b1b83d94cd2"),
    "contentvec": ("Yasuo414/ContentVec-ONNX", "b1759d646108cac3e8ec8f91bad7d992a7aa51b0",
                   "contentvec_756.onnx", "ccb69c20f26235b3833dd340138553b18d70b569f1f7b650fcd2114abd2859e7"),
    "contentvec_v1": ("Yasuo414/ContentVec-ONNX", "b1759d646108cac3e8ec8f91bad7d992a7aa51b0",
                      "contentvec_256_l9.onnx", "ddc8e2e322c0a31b3c465a4674fb9cc45d26cf29a6d0c346247cf7cc4f65cb00"),
}


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def download(name):
    repo, rev, fname, digest = ASSETS[name]
    folder = ROOT if name.startswith("contentvec") else ROOT / "sources"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (name + Path(fname).suffix)
    temp = path.with_suffix(".part")
    if not path.exists():
        url = f"https://huggingface.co/{repo}/resolve/{rev}/{fname}?download=true"
        print("Downloading", name, flush=True)
        subprocess.run(["curl.exe", "-fsSL", "--retry", "4", "--connect-timeout", "25",
                        "--max-time", "1200", "--proto", "=https", "--proto-redir", "=https",
                        "--output", str(temp), url], check=True)
        if sha(temp) != digest:
            raise ValueError(f"Hash mismatch for {name}")
        temp.replace(path)
    if sha(path) != digest:
        raise ValueError(f"Unexpected file, leaving it untouched: {path}")
    if path.suffix == ".zip":
        with ZipFile(path) as z:
            weights = [x for x in z.infolist() if x.filename.lower().endswith(".pth")
                       and not x.filename.startswith("__MACOSX/") and 10_000_000 < x.file_size < 150_000_000]
            if len(weights) != 1:
                raise ValueError(f"Expected one checkpoint in {path}, got {weights}")
            with z.open(weights[0]) as src, path.with_suffix(".pth").open("wb") as out:
                shutil.copyfileobj(src, out)
    print("Verified", name, flush=True)


if __name__ == "__main__":
    names = sys.argv[1:] or [name for name in ASSETS if name != "contentvec_v1"]
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(download, names))
