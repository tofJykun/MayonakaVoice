"""Prepare small GitHub Release assets without changing the portable ZIP."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
NAME = "MayonakaVoice-Windows-x64.zip"
SETUP = "MayonakaVoice-Setup-x64.zip"
GUIDE = "MayonakaVoice-QuickStart.html"
PART = 48 * 1024 * 1024
BUFFER = 1024 * 1024


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_atomic(path: Path, payload: bytes) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as fd:
        tmp = Path(fd.name)
        fd.write(payload)
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def split(source: Path, out: Path, expected: str, part_bytes: int = PART) -> list[dict]:
    """Reuse exact volumes. Never silently replace a different release."""
    if not 0 < part_bytes <= 100 * 1024 * 1024 or not 0 < source.stat().st_size <= 999 * part_bytes:
        raise ValueError("Invalid source size or volume size")
    if digest(source) != expected:
        raise ValueError("The original ZIP does not match the SHA-256 sidecar")
    out.mkdir(parents=True, exist_ok=True)
    records = []
    total = hashlib.sha256()
    with source.open("rb") as src:
        while src.tell() < source.stat().st_size:
            size = min(part_bytes, source.stat().st_size - src.tell())
            name = f"{source.name}.{len(records)+1:03d}"
            dest = out / name
            part = hashlib.sha256()
            remaining = size
            existing = dest.exists()
            tmp = None
            try:
                if not existing:
                    tmp = tempfile.NamedTemporaryFile(dir=out, delete=False, suffix=".writing")
                while remaining:
                    data = src.read(min(BUFFER, remaining))
                    if not data:
                        raise ValueError("Source changed during split")
                    part.update(data)
                    total.update(data)
                    if tmp is not None:
                        tmp.write(data)
                    remaining -= len(data)
                if tmp is not None:
                    tmp.close()
                    Path(tmp.name).rename(dest)
                if dest.stat().st_size != size or digest(dest) != part.hexdigest():
                    raise ValueError(f"{name} has unexpected data. Use a new output directory.")
            finally:
                if tmp is not None:
                    tmp.close()
                    Path(tmp.name).unlink(missing_ok=True)
            records.append(dict(name=name, size=size, sha256=part.hexdigest()))
    if total.hexdigest() != expected:
        raise ValueError("ZIP changed while reading")
    return records


def prepare(release: Path, tag: str, work: Path, out: Path, part_bytes: int = PART) -> dict:
    src = release / NAME
    expected, filename = (release / (NAME + ".sha256")).read_text("ascii").strip().split()
    if filename != NAME or not re.fullmatch("[0-9a-f]{64}", expected):
        raise ValueError("Bad SHA-256 sidecar")
    with zipfile.ZipFile(src) as z:
        meta = json.loads(z.read("MayonakaVoice/portable.json"))
        if (meta["app"] != "MayonakaVoice" or meta["platform"] != "windows-x86_64"
                or tag not in ("v" + meta["version"], "v" + meta["version"] + ".0")):
            raise ValueError("The release tag must match the portable package")
        names = {f.filename for f in z.infolist()}
        if len(names) != len(z.infolist()) or names != (
                {"MayonakaVoice/" + k for k in meta["files"]} | {"MayonakaVoice/portable.json"}):
            raise ValueError("Unexpected portable ZIP members")
        raw = sum(info.file_size for info in z.infolist())
        longest = max(len(info.filename) for info in z.infolist())
    parts = split(src, out, expected, part_bytes)
    manifest = dict(tag=tag, zip=NAME, size=src.stat().st_size, sha256=expected, expanded=raw,
                    longest=longest, entries=len(names), parts=parts)
    work.mkdir(parents=True, exist_ok=True)
    write_atomic(work / "inventory.json", json.dumps(manifest, indent=2).encode("ascii") + b"\n")
    print(f"Verified {len(parts)} parts, largest {max(r['size'] for r in parts):,} bytes. ZIP SHA-256 {expected}", flush=True)
    return manifest


def compile_setup(work: Path, info: dict) -> Path:
    compiler = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    if not compiler.is_file():
        raise RuntimeError("This step needs Windows x64 with the .NET Framework 4.x C# compiler.")
    exe = work / "MayonakaVoice-Setup.exe"
    index = work / "package.txt"
    lines = ["{tag} {size} {sha256} {expanded} {longest} {entries}".format(**info)]
    lines += ["{name} {size} {sha256}".format(**v) for v in info["parts"]]
    write_atomic(index, ("\n".join(lines) + "\n").encode("ascii"))
    env = dict(os.environ, TEMP=str(work), TMP=str(work))
    subprocess.run([
        str(compiler), "/nologo", "/optimize+", "/debug-", "/warn:4", "/warnaserror+",
        "/target:winexe", "/platform:x64", "/codepage:65001", "/utf8output",
        "/reference:System.dll,System.Core.dll,System.Drawing.dll,System.Windows.Forms.dll,System.IO.Compression.dll",
        "/win32icon:" + str(ROOT / "assets/Dot.ico"), "/resource:" + str(index) + ",package.txt",
        "/out:" + str(exe), str(ROOT / "distribution/Package.cs"), str(ROOT / "distribution/Setup.cs")
    ], cwd=work, env=env, check=True)
    return exe


def build(release: Path, work: Path, out: Path, info: dict) -> None:
    exe = compile_setup(work, info)
    readme = (ROOT/"distribution/README.txt").read_text("utf-8")
    for key, replacement in {
        "{tag}": info["tag"], "{parts}": str(len(info["parts"])), "{last}": f"{len(info['parts']):03d}",
        "{zip_sha256}": info["sha256"]
    }.items():
        readme = readme.replace(key, replacement)
    tmp = work / SETUP
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.write(exe, exe.name)
        z.writestr("README.txt", readme.replace("\n", "\r\n").encode("utf-8-sig"))
        z.write(work / "package.txt", "package.txt")
    with zipfile.ZipFile(tmp) as z:
        if z.testzip() or z.read(exe.name) != exe.read_bytes():
            raise RuntimeError("Setup ZIP is damaged")
    write_atomic(out / SETUP, tmp.read_bytes())
    write_atomic(out / GUIDE, (release / GUIDE).read_bytes())
    lines = [digest(out / s) + "  " + s for s in (SETUP, GUIDE)]
    lines.extend(rec["sha256"] + "  " + rec["name"] for rec in info["parts"])
    write_atomic(out / "SHA256SUMS.txt", ("\n".join(lines) + "\n").encode("ascii"))
    expected = {SETUP, GUIDE, "SHA256SUMS.txt"} | {v["name"] for v in info["parts"]}
    if {p.name for p in out.iterdir()} != expected:
        raise ValueError("Unexpected file in upload folder. Check contents before publishing.")
    print(f"{len(expected)} upload assets in {out}. Setup is {(out / SETUP).stat().st_size:,} bytes.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, default=ROOT / "release")
    parser.add_argument("--tag", default="v1.0.0")
    parser.add_argument("--volume-mib", type=int, default=48, choices=range(4, 97), metavar="4..96")
    parser.add_argument("--parts-only", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", args.tag):
        parser.error("Use a version tag like v1.0.0")
    release = args.release.resolve()
    out = release / ("GitHub-Upload-" + args.tag)
    work = ROOT / ".work" / ("github-parts-" + args.tag)
    info = prepare(release, args.tag, work, out, args.volume_mib * 1024 * 1024)
    if not args.parts_only:
        build(release, work, out, info)


if __name__ == "__main__":
    main()
