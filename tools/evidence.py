"""Stable, portable test identities. Never put embeddings, user paths or account data in a receipt."""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def voice_id(pack):
    """Canonical metadata covers both the model payload hash and any in-header data."""
    return sha256(json.dumps(pack.meta, ensure_ascii=False, allow_nan=False, sort_keys=True,
                             separators=(",", ":")).encode("utf-8")).hexdigest()


def runtime_id():
    files = [*sorted((ROOT/"dot").glob("*.py")), ROOT/"main.py", ROOT/"MayonakaVoice.spec",
             *(ROOT/"assets"/name for name in ("cuda.conf","cpu.conf","asr-compact.conf","mayonaka.lexicon")),
             ROOT/"native/process_audio.cpp", ROOT/"native/windows_speech.cpp"]
    result = sha256()
    for f in files:
        result.update(f.relative_to(ROOT).as_posix().encode("utf-8")+b"\0")
        result.update(sha256(f.read_bytes().replace(b"\r\n", b"\n")).digest())
    return result.hexdigest()


def save(path, payload):
    """Make interrupted long test runs resumable without leaving truncated reports."""
    buff = path.with_name(path.name+".tmp")
    buff.write_text(json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False)+"\n", encoding="utf-8")
    buff.replace(path)
