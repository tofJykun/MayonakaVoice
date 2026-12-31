"""Small offline tests for the GitHub release format and the actual Windows installer."""
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import zipfile

import pytest

from distribution import release_parts as parts


def fixture_zip(root: Path) -> Path:
    path = root / parts.NAME
    sample = random.Random(100).randbytes(4307)
    (root / "test.bin").write_bytes(sample)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("MayonakaVoice/MayonakaVoice.exe", sample)
        archive.writestr("MayonakaVoice/portable.json", json.dumps({
            "app": "MayonakaVoice", "version": "1.0", "platform": "windows-x86_64",
            "files": {"MayonakaVoice.exe": {"bytes": len(sample), "sha256": hashlib.sha256(sample).hexdigest()}},
        }))
    (root / (parts.NAME + ".sha256")).write_text(parts.digest(path) + "  " + path.name, "ascii")
    return path


def test_split_is_lossless_and_reuses_matching_volumes(tmp_path):
    source = fixture_zip(tmp_path)
    out = tmp_path / "volumes"
    entries = parts.split(source, out, parts.digest(source), 701)
    assert len(entries) > 4
    assert entries[0]["name"].endswith(".zip.001")
    assert all(r["size"] == 701 for r in entries[:-1])
    assert b"".join((out / r["name"]).read_bytes() for r in entries) == source.read_bytes()
    times = {p: p.stat().st_mtime_ns for p in out.iterdir()}
    assert parts.split(source, out, parts.digest(source), 701) == entries
    assert all(p.stat().st_mtime_ns == t for p, t in times.items())


def test_split_rejects_mismatch_without_overwriting(tmp_path):
    source = fixture_zip(tmp_path)
    out = tmp_path / "volumes"
    with pytest.raises(ValueError, match="original ZIP"):
        parts.split(source, out, "0"*64, 1000)
    assert not out.exists()
    out.mkdir()
    conflict = out / (source.name + ".001")
    conflict.write_bytes(b"foreign")
    with pytest.raises(ValueError, match="unexpected data"):
        parts.split(source, out, parts.digest(source), 1000)
    assert conflict.read_bytes() == b"foreign"
    assert list(out.iterdir()) == [conflict]


def test_bad_release_tag(tmp_path):
    fixture_zip(tmp_path)
    with pytest.raises(ValueError, match="release tag"):
        parts.prepare(tmp_path, "v3.1.0", tmp_path / "work", tmp_path / "parts", 701)


@pytest.mark.skipif(os.name != "nt", reason="Windows .NET Framework installer")
def test_setup_extraction_and_recovery(tmp_path):
    compiler = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    if not compiler.is_file():
        pytest.skip("Windows C# compiler missing")
    fixture_zip(tmp_path)
    work, out = tmp_path / "work", tmp_path / "parts"
    package = parts.prepare(tmp_path, "v1.0.0", work, out, 701)
    exe = parts.compile_setup(work, package)
    shutil.copy2(exe, out / exe.name)
    env = dict(os.environ, TEMP=str(work), TMP=str(work))
    subprocess.run([str(out / exe.name), "--verify"], cwd=work, env=env, check=True, timeout=15)
    harness = work / "Smoke.exe"
    subprocess.run([
        str(compiler), "/nologo", "/target:exe", "/platform:x64", "/codepage:65001",
        "/reference:System.dll,System.Core.dll,System.IO.Compression.dll",
        "/resource:" + str(work/"package.txt") + ",package.txt", "/out:" + str(harness),
        str(parts.ROOT/"distribution/Package.cs"), str(parts.ROOT/"distribution/setup_smoke.cs")
    ], cwd=work, env=env, check=True, timeout=30)
    result = subprocess.run([str(harness), str(tmp_path)], cwd=work, env=env, timeout=30, capture_output=True)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert b"tests passed" in result.stdout
