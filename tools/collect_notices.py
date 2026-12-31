"""Download verbatim upstream license files as distribution artifacts, never a user profile."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import subprocess
from urllib.parse import urlsplit


BASE = Path(__file__).resolve().parents[1]
FOLDER = BASE / ".work/notices"
REPOS = {
    "Codex-LICENSE":"openai/codex/rust-v0.180.0/LICENSE",
    "Codex-NOTICE":"openai/codex/rust-v0.180.0/NOTICE",
    "3D-Speaker":"modelscope/3D-Speaker/main/LICENSE",
    "X-ASR":"Gilgamesh-J/X-ASR/main/LICENSE",
    "SileroVAD":"snakers4/silero-vad/master/LICENSE",
    "OpenVoice":"myshell-ai/OpenVoice/main/LICENSE",
    "ContentVec":"auspicious3000/contentvec/main/LICENSE",
    "HuBERT-Soft":"bshall/hubert/main/LICENSE",
    "FunASR-MODEL":"modelscope/FunASR/main/MODEL_LICENSE",
    "SenseVoice":"FunAudioLLM/SenseVoice/main/LICENSE",
    "sherpa-onnx":"k2-fsa/sherpa-onnx/master/LICENSE",
    "ONNXRuntime":"microsoft/onnxruntime/main/LICENSE",
    "ONNXRuntime-Notices":"microsoft/onnxruntime/main/ThirdPartyNotices.txt",
    "Python":"python/cpython/v3.11.3/LICENSE",
    "Parselmouth":"YannickJadoul/Parselmouth/master/LICENSE",
}


def fetch(name):
    url = "https://raw.githubusercontent.com/" + REPOS[name]
    dest = FOLDER / (name + ".txt")
    if not dest.exists():
        tmp = dest.with_suffix(".part")
        subprocess.run(["curl.exe","--proto","=https","--proto-redir","=https","-fsSL","--connect-timeout","20",
                        "--max-time","120","--retry","3","-o",str(tmp),url],check=True)
        raw = tmp.read_bytes()
        if len(raw) < 40 or b"<html" in raw[:1000].lower():
            raise ValueError("Invalid document " + name)
        tmp.replace(dest)
    return (name,{"url":url,"sha256":hashlib.sha256(dest.read_bytes()).hexdigest()})


if __name__=="__main__":
    FOLDER.mkdir(parents=True,exist_ok=True)
    with ThreadPoolExecutor(4) as pool:
        info = dict(pool.map(fetch, REPOS))
    (FOLDER/"origins.json").write_text(json.dumps(info,indent=2),encoding="utf8")
    print("Saved",len(info),"upstream notices",flush=True)
