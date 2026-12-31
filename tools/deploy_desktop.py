"""Install a PyInstaller directory build and record its exact redistributable files."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import os
import shutil
import stat
import sys

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT/".work"
BUILD = WORK/"dist/MayonakaVoice"
EXE = "MayonakaVoice.exe"
RUNTIME = "AppRuntime"
RECEIPT = WORK/"desktop-files.json"


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def plain(path):
    return not (path.is_symlink() or getattr(path.stat(follow_symlinks=False),
                     "st_file_attributes",0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def inventory(root, *, previous=False):
    folder = root/RUNTIME
    if not folder.is_dir() or not plain(folder) or folder.resolve() != folder.absolute():
        raise ValueError("Missing or redirected AppRuntime")
    files = {}
    for path in sorted(folder.rglob("*")):
        if not plain(path) or not path.resolve().is_relative_to(folder):
            raise ValueError("Unexpected runtime link")
        if path.is_dir():
            continue
        if not path.is_file():
            raise ValueError("Unexpected runtime entry")
        files[path.relative_to(root).as_posix()] = digest(path)
    common = ("python311.dll","base_library.zip","PySide6/MSVCP140.dll","PySide6/Qt6Widgets.dll",
              "native/MayonakaAudio.dll","assets/mayonaka.lexicon")
    for required in common + (() if previous else ("native/MayonakaSpeech.dll","assets/asr-compact.conf")):
        if RUNTIME+"/"+required not in files:
            raise ValueError("Incomplete desktop runtime: "+required)
    return files


def verified_members(root=ROOT, receipt=RECEIPT, *, previous=False):
    record=json.loads(receipt.read_bytes())
    if not plain(root/EXE) or record["exe_sha256"] != digest(root/EXE):
        raise ValueError("Executable differs from the build")
    if record["files"] != inventory(root, previous=previous):
        raise ValueError("Unexpected runtime files or contents. Rebuild before packaging.")
    return record["files"]


def install():
    from PyInstaller.archive.readers import CArchiveReader
    if WORK.resolve()!=WORK or BUILD.resolve()!=BUILD or not BUILD.is_relative_to(WORK):
        raise ValueError("Refusing redirected build folder")
    if not plain(BUILD/EXE):
        raise ValueError("Expected a normal executable")
    archive=CArchiveReader(str(BUILD/EXE))
    if any(row[-1] in ("b","x","Z") for row in archive.toc.values()):
        raise ValueError("Unexpected self-extracting bundle")
    files = inventory(BUILD)
    if digest(BUILD/RUNTIME/"PySide6/MSVCP140.dll")!=digest(ROOT/".venv/Lib/site-packages/PySide6/MSVCP140.dll"):
        raise ValueError("Unexpected Qt C++ runtime")
    if shutil.disk_usage(ROOT).free<512*2**20:
        raise OSError("Free 512 MiB before deploying the newly built app")
    if (ROOT/RUNTIME).exists():
        # Every existing dependency must belong to a known local build. Never
        # silently remove unknown files or combine library versions.
        previous = verified_members(previous=True)
        if not set(previous).issubset(files):
            raise ValueError("The dependency list changed. Move the old AppRuntime aside and rebuild.")
    elif (ROOT/RUNTIME).is_symlink():
        raise ValueError("Redirected desktop runtime")
    replacements=[]
    try:
        for key, expected in [*files.items(), (EXE,digest(BUILD/EXE))]:
            target=ROOT/key
            if target.exists() and plain(target) and digest(target)==expected:
                continue
            if target.is_symlink() or target.resolve()!=target:
                raise ValueError("Redirected application path")
            target.parent.mkdir(parents=True,exist_ok=True)
            tmp=target.with_name(target.name+".new")
            if tmp.exists() or tmp.is_symlink():
                raise FileExistsError(tmp)
            replacements.append((tmp,target))
            with (BUILD/key).open("rb") as src, tmp.open("xb") as dst:
                shutil.copyfileobj(src,dst)
            if digest(tmp)!=expected:
                raise OSError("Desktop copy failed verification")
        for tmp,target in replacements:
            os.replace(tmp,target)
        receipt=RECEIPT.with_suffix(".json.new")
        with receipt.open("x",encoding="utf8") as stream:
            json.dump(dict(exe_sha256=digest(ROOT/EXE),files=files),stream,indent=2)
        os.replace(receipt,RECEIPT)
        print("Installed and verified",len(verified_members()),"runtime files. No one-file extraction.")
    finally:
        for tmp,target in replacements:
            if tmp.exists() and plain(tmp):
                tmp.unlink()


if __name__=="__main__":
    install()
