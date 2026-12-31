"""Build the portable Windows x64 distribution from an allowlist, without any account data."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import sys
import zipfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from dot import dependencies as deps, library, voicepack as vp

ASR=Path("D:/SherpaONNX-ASR")
TTS=Path("D:/SherpaONNX-TTS")
OUTPUT=ROOT/"release"
STAGE=OUTPUT/"MayonakaVoice"
RUNTIME=Path("Runtime")
T=RUNTIME/TTS.name
A=RUNTIME/ASR.name
VOICES=("kokoro:3","kokoro:92")
DIST=OUTPUT/"MayonakaVoice-Windows-x64.zip"
WORK=ROOT/".work"
VENDOR=WORK/"vendor/Codex"
NOTICES=WORK/"notices"
VENV=ROOT/".venv/Lib/site-packages"
GEN=WORK/"release-input"
BLOCKED={".part",".log",".pytest_cache",".pdb",".pyo",".pyc",".vvd",".wav",".mp3",".ogg",
         ".ckpt",".pth",".pt",".safetensors",".vpr",".htsvoice",".pem",".key",".db-wal",".sqlite",".env",
         ".ttf",".otf",".ttc",".otc",".fon",".fnt",".woff",".woff2",".eot",".pfa",".pfb"}


def as_json(obj):
    return json.dumps(obj,ensure_ascii=False,indent=2,sort_keys=True)+"\n"


def safe_name(rel):
    path=PurePosixPath(rel)
    if not path.parts or path.is_absolute() or {"..","__pycache__",".git",".codex",".ssh",".vscode"} & set(path.parts):
        raise ValueError(f"Unsafe name {rel}")
    if "\\" in str(rel) or ":" in str(rel) or path.suffix.casefold() in BLOCKED:
        raise ValueError(f"Forbidden file type {rel}")
    banned={"voices.bin","voice.bin","auth.json","history.jsonl","settings.json","installation.json",
            "profiles.json","credentials.json","token.json","config.toml","cookies.txt","sessions.json"}
    if path.name.casefold() in banned or path.parts[0].lower() in {"data","reports","samples","work"}:
        raise ValueError(f"Personal or non-stock file {rel}")
    return path.as_posix()


def inventory():
    table={}
    GEN.mkdir(exist_ok=True,parents=True)
    def add(src,dest):
        key=safe_name(Path(dest).as_posix())
        if not src.is_file() or src.is_symlink() or not any(src.resolve().is_relative_to(directory.resolve())
                                                           for directory in (ROOT,ASR,TTS)):
            raise ValueError(f"Missing/unexpected source {src}")
        if key in table and src.resolve()!=table[key].resolve():
            raise ValueError(f"Filename collision: {key}")
        table[key]=src
    def tree(folder,dest,*,vendor=False):
        if not folder.is_dir():
            raise FileNotFoundError(folder)
        for p in sorted(folder.rglob("*")):
            rel=p.relative_to(folder)
            if not p.is_file() or "__pycache__" in rel.parts or p.suffix.lower() in {".pyc",".pyo",".htsvoice",".exp",".pdb",".c",".h",".pxd"}:
                continue
            if not vendor and (p.suffix.lower() in {".exe",".bat",".ps1",".cmd",".sh"} or rel.parts[0]=="bin"):
                continue
            if p.name.lower() in ("direct_url.json","record","installer","requested","entry_points.txt"):
                continue
            add(p,dest/rel)
    add(ROOT/"MayonakaVoice.exe","MayonakaVoice.exe")
    from tools.deploy_desktop import verified_members
    for member in verified_members():
        add(ROOT / member, member)
    add(ROOT/"docs/PORTABLE.txt","README.txt")
    add(ROOT/"docs/REDISTRIBUTION.md","NOTICE.md")
    for name in ("TECHNICAL.md", "VOICE-FORMAT.md", "VOICE-GUIDE.md", "BRIEF-REPLIES.md", "SYMBOL-READING.md",
                 "BUILD.md", "REDISTRIBUTION.md", "PORTABLE.txt", "PROSODY.md"):
        add(ROOT/"docs"/name, Path("Docs")/name)
    if json.loads((VENDOR/"codex-package.json").read_bytes())["version"]!="0.180.0":
        raise ValueError("Unpinned Codex runtime")
    tree(VENDOR,RUNTIME/"Codex",vendor=True)
    for name in (*deps.CORE_ASR,*deps.ASR_TOOLS):
        add(ASR/name,A/name)
    tree(ASR/"wake",A/"wake")
    for name in (*deps.CORE_TTS,*deps.TTS_TOOLS,f"{deps.KOKORO}/LICENSE", f"{deps.KOKORO}/dict/jieba.dict.utf8",
                 "piper-plus/NOTICE.md","phonetics/COPYING"):
        if not name.startswith("laura/"):
            add(TTS/name,T/name)
    for name in ("piper-plus/licenses","phonetics/piper_tts/espeak-ng-data","phonetics/piper_plus_g2p",
                 "phonetics/openjtalk","phonetics/jpdeps","cantonese","japanese"):
        tree(TTS/name,T/name)
    for item in (TTS/"phonetics").glob("*.dist-info"):
        if item.name.startswith(("piper_plus_g2p-","piper_tts-")):
            tree(item,T/"phonetics"/item.name)
    # Native voice plug-ins carry their own ONNX graphs. Ship only shared token tables and rules.
    from tools.piper_terms import execute as verify_mandarin_terms
    verify_mandarin_terms("check", TTS)
    for family,keys in (("piper",library.PIPER),("cast",library.CAST)):
        for name in keys:
            parent=library.voice_path(TTS,family+":"+name)
            for path in parent.iterdir():
                if path.is_file() and (path.name in ("lexicon.txt","tokens.txt","MODEL_CARD","LICENSE")
                                       or path.name.endswith((".onnx.json",".fst"))):
                    add(path,T/path.relative_to(TTS))
    marker=GEN/"voma-v1.json"
    marker.write_text(as_json(dict(version=1,directory="Voices",stock=2)),encoding="utf-8")
    add(marker,T/marker.name)
    packs,_=vp.scan(TTS)
    for key in VOICES:
        pack=packs[key]
        if (pack.meta.get("license")!="Apache-2.0" or pack.meta["kind"]!="kokoro" or
                pack.meta["origin"]!="https://huggingface.co/hexgrad/Kokoro-82M-v1.1-zh"):
            raise ValueError("Unapproved stock voice")
        add(pack.verify(),T/"Voices"/(key.replace(":","_")+".voma"))
    origins=json.loads((NOTICES/"origins.json").read_bytes())
    for name,info in origins.items():
        path=NOTICES/(name+".txt")
        if vp.checksum(path)!=info["sha256"]:
            raise ValueError("Notice changed: "+name)
        add(path,Path("Licenses")/path.name)
    add(NOTICES/"origins.json","Licenses/origins.json")
    add(ROOT/"assets/CMUdict-LICENSE.txt","Licenses/CMUdict-LICENSE.txt")
    for folder in VENV.glob("*.dist-info"):
        if not folder.name.lower().startswith(("numpy-","pyinstaller-","cffi-","sounddevice-","soxr-","h11-",
               "pycparser-","packaging-","wsproto-","sherpa_onnx","praat_parselmouth-","pyside6_","shiboken6-","miniaudio-")):
            continue
        for path in folder.rglob("*"):
            if path.is_file() and any(word in path.name.lower() for word in ("license","copyright","copying","notice","exception")):
                add(path,Path("Licenses/Python")/folder.name/path.relative_to(folder))
    # A buildable source snapshot, with no voice samples, user settings or working files.
    for pattern in ("main.py","dot/*.py","MayonakaVoice.spec","build.ps1","requirements*.txt",
                    "native/process_audio.cpp","native/windows_speech.cpp","native/build.ps1",
                    "assets/cuda.conf","assets/cpu.conf","assets/asr-compact.conf","assets/component-pins.json","assets/mayonaka.lexicon","assets/Dot.ico","assets/dot.png",
                    "assets/CMUdict-LICENSE.txt",
                    "tools/*.py","tools/nvidia-wheels.json","tools/gsv-pins.json","tools/bertpp-pins.json",
                    "tools/test_*.ps1","tests/*.py","docs/BUILD.md",
                    "docs/PORTABLE.txt","docs/REDISTRIBUTION.md","docs/TECHNICAL.md","docs/VOICE-FORMAT.md",
                    "docs/VOICE-GUIDE.md","docs/BRIEF-REPLIES.md","docs/SYMBOL-READING.md","docs/PROSODY.md"):
        for path in ROOT.glob(pattern):
            add(path,Path("Source")/path.relative_to(ROOT))
    if len({k.casefold() for k in table})!=len(table):
        raise ValueError("Case-insensitive path collision")
    return dict(sorted(table.items()))


def stage():
    table=inventory()
    if not STAGE.resolve().is_relative_to(ROOT.resolve()):
        raise ValueError("Release folder must remain inside this project")
    STAGE.mkdir(exist_ok=True,parents=True)
    needed=sum(src.stat().st_size for name,src in table.items() if not (STAGE/name).is_file()
               or (STAGE/name).stat().st_size!=src.stat().st_size)
    if shutil.disk_usage(STAGE).free < needed + 512*1024**2:
        raise OSError("Insufficient space to stage all dependencies and leave 512 MiB free")
    details={}
    print(f"Staging {len(table)} files",flush=True)
    for i,(name,source) in enumerate(table.items()):
        target=STAGE/name
        if not target.resolve().is_relative_to(STAGE.resolve()) or target.is_symlink():
            raise ValueError("Refusing to overwrite external path "+name)
        expected=vp.checksum(source)
        if not target.is_file() or target.stat().st_size!=source.stat().st_size or vp.checksum(target)!=expected:
            target.parent.mkdir(parents=True,exist_ok=True)
            partial=target.with_name(target.name+".staging")
            if partial.is_symlink():
                raise ValueError(partial)
            shutil.copyfile(source,partial)
            if vp.checksum(partial)!=expected:
                raise IOError("Staging hash mismatch "+name)
            partial.replace(target)
        details[name]=dict(bytes=source.stat().st_size,sha256=expected)
        if not i%500:
            print(i, name,flush=True)
    manifest=dict(app="MayonakaVoice",version="1.0",platform="windows-x86_64",layout=1,
                  voices=list(VOICES),files=details)
    (STAGE/"portable.json").write_text(as_json(manifest),encoding="utf-8")
    verify_stage(details)
    print("Staged",len(details),"files",sum(v["bytes"] for v in details.values()),"bytes",flush=True)
    return details


def verify_stage(details):
    from tools.check_frozen import verify as check_frozen
    actual={p.relative_to(STAGE).as_posix() for p in STAGE.rglob("*") if p.is_file()}
    extra=actual-(details.keys()|{"portable.json"})
    if extra:
        raise ValueError(f"Stage is not clean. Move extra files outside stage first: {sorted(extra)[:6]}")
    if set(details)-actual:
        raise ValueError("Missing staged files")
    report=deps.inspect(STAGE/A,STAGE/T, full=False)
    if any(report.values()):
        raise ValueError(report)
    voices,invalid=vp.scan(STAGE/T)
    if set(voices)!=set(VOICES) or invalid:
        raise ValueError("Unexpected portable voices")
    for voice in voices.values():
        voice.verify()
    if vp.checksum(ROOT/"MayonakaVoice.exe")!=vp.checksum(STAGE/"MayonakaVoice.exe"):
        raise ValueError("Local and portable executables differ")
    check_frozen(STAGE/"MayonakaVoice.exe", STAGE/RUNTIME)


def zip_release(details):
    partial=DIST.with_suffix(".zip.part")
    # The old archive must stay intact until the replacement is fully checked.
    # Budget for incompressible content, ZIP metadata and the rest of Windows.
    if partial.exists() or partial.is_symlink() or partial.resolve().parent != OUTPUT.resolve():
        raise ValueError("Unexpected ZIP temporary path")
    worst = sum(r["bytes"] for r in details.values()) + 512*1024**2
    if shutil.disk_usage(OUTPUT).free < worst:
        raise OSError(f"Free at least {worst/1024**3:.2f} GiB before creating a new ZIP")
    try:
        write_verified_zip(details, partial)
    finally:
        if partial.is_file() and not partial.is_symlink() and partial.resolve().parent == OUTPUT.resolve():
            partial.unlink()


def write_verified_zip(details, partial):
    print("Writing ZIP",flush=True)
    entries=["portable.json"]+list(details)
    with zipfile.ZipFile(partial,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=2,allowZip64=True) as z:
        for i,k in enumerate(entries):
            if i%25==0 and shutil.disk_usage(OUTPUT).free < 384*1024**2:
                raise OSError("Low disk space. Original ZIP retained.")
            z.write(STAGE/k,"MayonakaVoice/"+k)
            if i%500==0:
                print(i,k,flush=True)
    with zipfile.ZipFile(partial) as z:
        if z.namelist()!=["MayonakaVoice/"+k for k in entries]:
            raise ValueError("Unexpected members")
        for k,r in details.items():
            with z.open("MayonakaVoice/"+k) as src:
                if hashlib.file_digest(src,"sha256").hexdigest()!=r["sha256"]:
                    raise ValueError("Archive verification failed: "+k)
        if z.read("MayonakaVoice/portable.json")!=(STAGE/"portable.json").read_bytes():
            raise ValueError("Archive manifest mismatch")
    partial.replace(DIST)
    digest=vp.checksum(DIST)
    DIST.with_suffix(".zip.sha256").write_text(digest+"  "+DIST.name+"\n",encoding="ascii")
    print("Verified",DIST,DIST.stat().st_size,digest,flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage",action="store_true",help="Stage without writing a ZIP")
    args=parser.parse_args()
    files=stage()
    if not args.stage:
        zip_release(files)
