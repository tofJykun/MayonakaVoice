"""Read the public directory of user-selected archives without extracting or running a file."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
AUDIO = {".wav", ".flac", ".mp3", ".ogg", ".aiff", ".opus"}
MODELS = {".onnx", ".pth", ".npy", ".pt", ".voma", ".safetensors", ".ckpt"}
INSTALLERS = {".exe", ".msi", ".bin", ".msu", ".cab"}


def inventory(exe, base, path):
    result = {"source":path.relative_to(base).as_posix(), "bytes":path.stat().st_size}
    if re.search(r"\.part0*[2-9]\d*\.rar$",path.name,re.I):
        return result | {"format":"volume", "decision":"随首卷读取"}
    proc = subprocess.run([exe, "l", "-sccUTF-8", "-slt", "-p-", str(path)],
                          capture_output=True, stdin=subprocess.DEVNULL, timeout=60, check=False)
    text = proc.stdout.decode("utf-8","replace").replace("\r","")
    members = []
    for group in text.partition("----------\n")[2].split("\n\n"):
        entry = dict(row.split(" = ",1) for row in group.splitlines() if " = " in row)
        if "Path" in entry and entry.get("Folder") != "+":
            members.append(entry)
    extensions=Counter(Path(m["Path"]).suffix.casefold() for m in members)
    encrypted=sum(m.get("Encrypted")=="+" for m in members)
    audio=[m for m in members if Path(m["Path"]).suffix.casefold() in AUDIO]
    def count(s):
        return sum(extensions[k] for k in s)
    names={Path(m["Path"]).name.casefold() for m in members}
    if encrypted:
        decision="已加密，未提取"
    elif proc.returncode or not members:
        decision="未能读取公开目录"
    elif "voice.d" in names or "voice.inf" in names or path.name=="新葛平v1.0.beta.zip":
        decision="袅袅格式，已保留原包用于本机葛平音源"
    elif count(MODELS):
        decision="含待核实的模型"
    elif count(INSTALLERS):
        decision="安装包，未执行" + ("，附短音频" if audio else "")
    else:
        decision="未找到可直接加载的模型"
    return result | {"format":path.suffix[1:],"decision":decision, "files":len(members),
                     "encrypted":encrypted,"installers":count(INSTALLERS),"model_files":count(MODELS),
                     "audio_files":len(audio),
                     "max_audio_bytes":max((int(m["Size"]) for m in audio),default=0),
                     "extensions":dict(extensions)}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    args=parser.parse_args()
    base=args.folder.resolve(strict=True)
    exe=shutil.which("7z")
    if not exe:
        raise SystemExit("Install 7-Zip or NanaZip to inspect the archive directories.")
    rows=[inventory(exe,base,p) for p in sorted(base.rglob("*")) if p.is_file()
          and p.suffix.lower() in (".rar",".zip",".7z") and p.resolve().is_relative_to(base)]
    out=ROOT/"reports"
    out.mkdir(exist_ok=True)
    (out/"source-archives.json").write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding="utf-8")
    totals=Counter(d["decision"] for d in rows)
    print(len(rows), "archives", dict(totals))
    for d in rows:
        if d.get("model_files") or d.get("audio_files") or "未能" in d["decision"]:
            print(d["source"],d["decision"],d.get("extensions",{}))


if __name__=="__main__":
    main()
