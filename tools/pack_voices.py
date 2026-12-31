"""Create and verify the local single-file sound library. Do not silently reinstall removed packs."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dot import voicepack as vp
from dot.library import profiles, profile_id, native_language, voice_path
from dot.settings import TTS_HOME, VOICE_UPGRADES, stock_voices

DEST = vp.folder(TTS_HOME)
SOURCES = ROOT / "assets/voice-sources.json"
SINGERS = json.loads(SOURCES.read_bytes()) if SOURCES.is_file() else {}
GROUP = {"rvc": "vocaloid", "openvoice": "creator", "sovits": "creator", "cast": "character",
         "piper": "piper", "fanchen": "fanchen", "yue": "chinese", "melo": "chinese", "kokoro": "kokoro"}
SHIFTS = {"tianyi": 1.5, "miku": 3., "miku_soft": 2., "mambo": 3., "teto": 2.}


def package(key, zh, en, order, model=None, *, replace=False):
    family, name = key.split(":")
    if key in ("kokoro:3", "kokoro:58"):
        order = 0
    group = GROUP[family]
    if name == "mambo":
        group = "character"
    if name == "tianyi":
        group = "chinese"
    vector = style = None
    meta = dict(id=key, zh=zh, en=en, group=group, order=order, lang=native_language(key))
    if family == "rvc":
        if name in SINGERS:
            source = SINGERS[name]
            meta.update(group=source["group"], origin=f"https://huggingface.co/{source['repo']}",
                        revision=source["revision"], source_sha256=source["sha256"],
                        semitones=source["semitones"], f0=133 if name in ("kaito","len") else 230)
        else:
            meta["semitones"] = SHIFTS.get(name, 0.)
        model = model or TTS_HOME / "rvc" / (name + ".onnx")
        info = json.loads(model.with_suffix(".json").read_bytes())
        if info.get("sha256") and info["sha256"] != vp.checksum(model):
            raise ValueError("Unverified converter graph for " + key)
        meta.update(sample_rate=int(info["sample_rate"]), rvc_version=info["version"], speaker=info["speaker"])
    elif family == "sovits":
        model = TTS_HOME / "sovits" / (name + ".onnx")
        meta.update(origin="https://huggingface.co/sparanoid/milky-green-sovits", sample_rate=32000)
    elif family == "openvoice":
        vector = np.load(TTS_HOME / "openvoice" / (name + ".npy"), allow_pickle=False)
        meta.update(f0=118, origin="https://huggingface.co/myshell-ai/OpenVoiceV2")
    else:
        if family in ("cast", "piper"):
            model, = voice_path(TTS_HOME, key).glob("*.onnx")
        profile = profiles(TTS_HOME).get(key)
        if not profile or not profile["usable"]:
            raise ValueError("Voice has no tested reference: " + key)
        path = TTS_HOME / "openvoice" / (profile_id(key) + ".npy")
        if vp.checksum(path) != profile["sha256"]:
            raise ValueError("Unexpected tone profile: " + key)
        vector = np.load(path, allow_pickle=False)
        meta.update(f0=profile["f0"], origin="https://github.com/k2-fsa/sherpa-onnx/releases/tag/tts-models")
        if family == "kokoro":
            with (TTS_HOME / "kokoro-multi-lang-v1_1/voices.bin").open("rb") as bank:
                bank.seek(int(name) * vp.STYLE_BYTES)
                style = bank.read(vp.STYLE_BYTES)
            meta.update(origin="https://huggingface.co/hexgrad/Kokoro-82M-v1.1-zh", license="Apache-2.0")
    filename = (meta["group"] + "_" if family in ("rvc","sovits","cast","openvoice") else "") + key.replace(":", "_")
    dest = DEST / (filename + ".voma")
    if dest.exists() and not replace:
        item = vp.read(dest)
        item.verify()
        if item.key != key:
            raise ValueError("Voice ID mismatch")
        return item
    return vp.write(dest, meta, model=model, vector=vector, style=style, replace=replace)


def upgrade_styles():
    """Upgrade existing v1 profiles only. Never resurrect a deleted voice."""
    packs, _ = vp.scan(TTS_HOME)
    for key, item in packs.items():
        if not key.startswith("kokoro:") or item.meta["kind"] != "profile":
            continue
        with (TTS_HOME / "kokoro-multi-lang-v1_1/voices.bin").open("rb") as bank:
            bank.seek(int(key.split(":")[1]) * vp.STYLE_BYTES)
            style = bank.read(vp.STYLE_BYTES)
        data = dict(item.meta, origin="https://huggingface.co/hexgrad/Kokoro-82M-v1.1-zh", license="Apache-2.0")
        vp.write(item.path, data, style=style, replace=True)


def install_stock(replace=False):
    if vp.managed(TTS_HOME) and not replace:
        raise RuntimeError("Library initialized. Use --restore-stock to restore deleted default voices explicitly.")
    if not SINGERS:
        raise RuntimeError("Local catalog restoration requires assets/voice-sources.json")
    zh, en = stock_voices(False), stock_voices(True)
    # Legacy vectors can remain as private export inputs. Do not recreate a
    # superseded plug-in when restoring unrelated factory voices.
    present, _ = vp.scan(TTS_HOME)
    for old, new in VOICE_UPGRADES.items():
        if new in present or old == "profile:vs_tianyi":
            zh.pop(old, None)
    for index, (key, label) in enumerate(zh.items()):
        if key.split(":", 1)[1] in SINGERS:
            continue
        item = package(key, label, en[key], index, replace=replace)
        if index % 30 == 0:
            print(index, item.key, flush=True)
    vp.clear()
    packs, errors = vp.scan(TTS_HOME)
    if errors or not set(zh).issubset(packs):
        raise RuntimeError((errors, set(zh)-packs.keys()))
    marker = TTS_HOME / "voma-v1.json"
    marker.write_text(json.dumps(dict(version=1, directory="Voices", stock=len(zh))), encoding="utf-8")
    print("Registered",len(packs),"local .voma files",flush=True)


def verify():
    items, bad = vp.scan(TTS_HOME)
    if not items or bad:
        raise ValueError(f"Invalid plug-ins: {bad}")
    for key, item in items.items():
        item.verify()
        if item.meta.get("embedding"):
            item.vector()
    print(len(items),"verified voice files",sum(p.path.stat().st_size for p in items.values()),"bytes",flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    actions = ap.add_mutually_exclusive_group(required=True)
    actions.add_argument("--init", action="store_true")
    actions.add_argument("--restore-stock", action="store_true")
    actions.add_argument("--verify", action="store_true")
    actions.add_argument("--upgrade-styles", action="store_true")
    args = ap.parse_args()
    if args.upgrade_styles:
        upgrade_styles()
    elif not args.verify:
        install_stock(args.restore_stock)
    verify()
