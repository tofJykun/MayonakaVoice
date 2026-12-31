"""Prepare checked, source-disjoint speech for CPU speaker adaptation. Developer use only."""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DOT_CPU", "1")
from dot.resources import load_numpy
np = load_numpy()
import soxr
from dot.conversion import pitches
from dot.ort import Session
from dot.paths import TTS_HOME
from dot.runtime import available_commit_mib, available_physical_mib, require_memory

CONTENTVEC = "ccb69c20f26235b3833dd340138553b18d70b569f1f7b650fcd2114abd2859e7"


def checksum(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def checked_splits(rows):
    """Keep the entire input recording and every duplicate in only one split."""
    sources, unique = {}, set()
    for r in rows:
        if r["split"] not in ("train", "dev", "holdout"):
            raise ValueError("Unexpected split")
        if r["split"] != sources.setdefault(r["source"], r["split"]):
            raise ValueError("Source overlap")
        if r["pcm"] in unique or len(r["pcm"]) != 64 or not set(r["pcm"]) <= set("0123456789abcdef"):
            raise ValueError("Duplicate or invalid PCM identifier")
        unique.add(r["pcm"])
    if not set(sources.values()) >= {"train", "dev", "holdout"}:
        raise ValueError("Prepare distinct training, development and test sets")
    return [r for r in rows if r["split"] != "holdout"]


def features(x, rate, encoder, floor):
    x = np.asarray(x, dtype=np.float32)
    if x.ndim != 1 or not 16000 <= rate <= 96000 or not 2.5 <= len(x) / rate <= 21:
        raise ValueError("Use a mono speech clip of 2.5–21 seconds")
    x = x - x.mean()
    peak = float(abs(x).max())
    if not np.isfinite(peak) or peak < .008:
        raise ValueError("Bad audio level")
    # Use the identical 120 ms reflection boundary and feature alignment as runtime.
    a = soxr.resample(x, rate, 16000, quality="HQ")
    a = np.pad(a, (1920, 1920), mode="reflect")
    a = (a - a.mean()) / np.sqrt(a.var() + 1.e-7)
    units = encoder.run(None, {"audio": a[None].astype("f")})[0][0]
    raw = soxr.resample(x * (.88/peak), rate, 32000, quality="HQ")
    n = min(len(raw)//320, len(units)*2-24)
    pitch, f0 = pitches(a, n+24, 0, floor=floor)
    phones = np.repeat(units, 2, axis=0)[12:12+n]
    if phones.shape != (n, 768) or n < 200 or not np.isfinite(phones).all():
        raise ValueError("Invalid ContentVec output")
    return dict(phone=phones.astype("f2"), pitch=pitch[0, 12:12+n].astype("i2"),
                f0=f0[0, 12:12+n], wave=np.round(raw[:n*320]*32767.).astype("i2"))


def prepare(rows, load, folder, *, floor=65.):
    if os.name == "nt":
        ctypes.windll.kernel32.SetPriorityClass(ctypes.c_void_p(-1), 0x4000)
    path = TTS_HOME / "rvc/contentvec.onnx"
    if checksum(path) != CONTENTVEC:
        raise ValueError("Check content encoder")
    rows = checked_splits(rows)
    folder.mkdir(exist_ok=True, parents=True)
    report = folder / "input.json"
    manifest = dict(version=1, contentvec=CONTENTVEC, pitch_floor=floor, rows=[
        {k:r[k] for k in ("source", "pcm", "split", "f0", "active")} for r in rows])
    if report.exists() and json.loads(report.read_bytes()) != manifest:
        raise ValueError("Do not mix incompatible corpora in one run")
    report.write_text(json.dumps(manifest, indent=1), encoding="utf8")
    require_memory(1100)
    t0 = time.monotonic()
    encoder = Session(path, gpu=False)
    try:
        for i, r in enumerate(rows):
            if available_commit_mib() < 1910 or available_physical_mib() < 420:
                raise MemoryError("Saved progress. Resume after other software releases memory.")
            out = folder / (r["pcm"] + ".npz")
            if out.exists():
                continue
            x, rate = load(r)
            batch = features(x, rate, encoder, floor)
            with out.with_suffix(".part").open("wb") as f:
                np.savez(f, **batch)
            out.with_suffix(".part").replace(out)
            if i%10 == 0 or i+1 == len(rows):
                print("Encoded", i+1, "of", len(rows), "elapsed", round(time.monotonic()-t0, 1),
                      "headroom", available_commit_mib(), available_physical_mib(), flush=True)
    finally:
        encoder.close()
