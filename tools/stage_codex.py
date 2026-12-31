"""Stage the pinned Windows x64 distribution from the official OpenAI npm package."""
from __future__ import annotations
from pathlib import Path, PurePosixPath
import base64
import hashlib
import shutil
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.180.0"
HASH = "d2lvL89PG2IqUOoF66EeGOUP9swhXcXDrjcEUqf0oEwa6jUWbGGpi6pnZWugr4UsqsHNcPgMlA5JnHINRH6g0Q=="
PREFIX = PurePosixPath("package/vendor/x86_64-pc-windows-msvc")
CACHE = ROOT / ".work" / f"codex-{VERSION}-win32-x64.tgz"
DEST = ROOT / ".work/vendor/Codex"


def stage():
    if not CACHE.is_file():
        url = "https://registry.npmjs.org/@openai/codex/-/" + CACHE.name
        tmp = CACHE.with_suffix(".part")
        subprocess.run(["curl.exe", "-fsSL", "--retry", "3", "--proto", "=https", "--proto-redir",
                        "=https", "--connect-timeout", "24", "--output", str(tmp), url], check=True)
        tmp.replace(CACHE)
    with CACHE.open("rb") as f:
        if base64.b64encode(hashlib.file_digest(f, "sha512").digest()).decode() != HASH:
            raise ValueError("Unrecognized OpenAI Codex archive")
    with tarfile.open(CACHE, "r|gz") as bundle:
        for member in bundle:
            path = PurePosixPath(member.name)
            if not member.isfile() or not path.is_relative_to(PREFIX):
                continue
            rel = path.relative_to(PREFIX)
            if ".." in rel.parts or "\\" in member.name or ":" in member.name:
                raise ValueError("Unexpected path")
            out = DEST.joinpath(*rel.parts)
            if not out.resolve().is_relative_to(DEST.resolve()):
                raise ValueError("Unexpected destination")
            out.parent.mkdir(parents=True, exist_ok=True)
            with bundle.extractfile(member) as src, out.open("wb") as dst:
                shutil.copyfileobj(src, dst, 1024*1024)
    print("Verified and staged", VERSION, len(list(DEST.rglob("*.*"))), "files", flush=True)


if __name__ == "__main__":
    stage()
