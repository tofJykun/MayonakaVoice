"""Acquire only pinned model weights for locally installed, non-executable MayonakaVoice voices."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from urllib.parse import quote
from zipfile import ZipFile

BASE = Path(__file__).resolve().parents[1]
ROOT = Path("D:/SherpaONNX-TTS/rvc/sources/collection")
CATALOG = json.loads((BASE / "assets/voice-sources.json").read_bytes())


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def resume(url, archive, size):
    """Bound each retry to one 16 MiB range. Accept only complete HTTP 206 bodies."""
    import time
    start = archive.stat().st_size if archive.exists() else 0
    while start < size:
        end = min(start + 16 * 1024**2, size) - 1
        length = end - start + 1
        chunk = archive.with_suffix(".range")
        for attempt in range(4):
            process = subprocess.run(["curl.exe", "-fsSL", "--proto", "=https", "--proto-redir", "=https",
                        "--connect-timeout", "20", "--max-time", "105", "--range", f"{start}-{end}",
                        "--max-filesize", str(length), "-o", str(chunk), "-w", "%{response_code}", url],
                        stdout=subprocess.PIPE)
            if process.returncode == 0 and process.stdout == b"206" and chunk.stat().st_size == length:
                break
            time.sleep(1 + attempt)
        else:
            raise OSError(f"Failed range for {archive.name} at {start}")
        with archive.open("ab") as dst, chunk.open("rb") as src:
            shutil.copyfileobj(src, dst, length=1024*1024)
        chunk.unlink()
        start = end + 1
        print(archive.stem, "verified length", start, "/", size, flush=True)


def install(key):
    row = CATALOG[key]
    dest = ROOT / (key + ".pth")
    receipt = dest.with_suffix(".json")
    if dest.is_file() and receipt.is_file():
        receipt_data = json.loads(receipt.read_bytes())
        if receipt_data["sha256"] == row["sha256"] and receipt_data["weight_sha256"] == sha(dest):
            print("Verified", key, flush=True)
            return
        raise ValueError(f"Unrecognized local checkpoint: {key}")
    ROOT.mkdir(parents=True, exist_ok=True)
    url = f"https://huggingface.co/{row['repo']}/resolve/{row['revision']}/{quote(row['file'])}?download=true"
    archive = dest.with_suffix(".part")
    if not archive.exists() or archive.stat().st_size != row["bytes"] or sha(archive) != row["sha256"]:
        print("Fetching", key, row["bytes"], flush=True)
        if archive.exists() and archive.stat().st_size >= row["bytes"]:
            raise ValueError("Unexpected contents in local download buffer " + key)
        resume(url, archive, row["bytes"])
    if archive.stat().st_size != row["bytes"] or sha(archive) != row["sha256"]:
        raise ValueError("Bad transfer: " + key)
    if row["file"].lower().endswith(".zip"):
        tmp = dest.with_suffix(".model-part")
        with ZipFile(archive) as pack:
            choices = [item for item in pack.infolist() if item.filename.lower().endswith(".pth")
                       and 12_000_000 <= item.file_size < 275_000_000
                       and not item.filename.startswith("__MACOSX/")]
            if row.get("member"):
                choices = [item for item in choices if item.filename == row["member"]]
            if len(choices) != 1:
                raise ValueError(f"{key}: select a single model from {[f.filename for f in choices][:10]}")
            with pack.open(choices[0]) as src, tmp.open("wb") as out:
                shutil.copyfileobj(src, out, 1024*1024)
            print("Model", key, choices[0].filename[:94], choices[0].file_size, flush=True)
        tmp.replace(dest)
        archive.unlink()  # Private verified download buffer, never a user's original.
    elif row["file"].lower().endswith(".pth"):
        archive.replace(dest)
    else:
        raise ValueError(row["file"])
    receipt.write_text(json.dumps(dict(row, weight_sha256=sha(dest)), ensure_ascii=False, indent=2), encoding="utf-8")
    print("Verified", key, flush=True)


if __name__ == "__main__":
    with ThreadPoolExecutor(3) as pool:
        futures = [pool.submit(install, key) for key in sys.argv[1:] or CATALOG]
        for future in futures:
            future.result()
