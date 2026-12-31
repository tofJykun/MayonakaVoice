"""Fast startup checks. The release manifest supplies sizes for offline repair diagnostics."""
from __future__ import annotations

import json
from pathlib import Path

from . import paths, voicepack


SENSE = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"
XASR = "sherpa-onnx-x-asr-zipformer-transducer-zh-en-punct-int8-2026-06-03"
KOKORO = "kokoro-multi-lang-v1_1"
SUPER = "sherpa-onnx-supertonic-3-tts-int8-2026-05-11"
YUE = "vits-cantonese-hf-xiaomaiiwn"
CORE_ASR = (f"{SENSE}/model.int8.onnx", f"{SENSE}/tokens.txt", "silero_vad.onnx")
CORE_TTS = tuple(f"{KOKORO}/{k}" for k in ("model.onnx", "tokens.txt", "lexicon-zh.txt",
                  "lexicon-us-en.txt", "date-zh.fst", "number-zh.fst", "phone-zh.fst"))
ASR_TOOLS = (f"{XASR}/encoder-epoch-99-avg-1.int8.onnx", f"{XASR}/decoder-epoch-99-avg-1.onnx",
             f"{XASR}/joiner-epoch-99-avg-1.int8.onnx", f"{XASR}/tokens.txt",
             "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx", "wake/pypinyin/__init__.py")
TTS_TOOLS = ("openvoice/portable.onnx", "openvoice/tone_color_extract_model.onnx",
             "rvc/contentvec.onnx", "sovits/hubert.onnx", "laura/model.onnx", "laura/config.json",
             "piper-plus/base.onnx", "piper-plus/base.onnx.json", "piper-plus/base-0.npy", "piper-plus/base-1.npy",
             "phonetics/piper_tts/espeakbridge.pyd", "phonetics/piper_plus_g2p/__init__.py")


def missing(base, names):
    results = []
    for key in names:
        path = base / key
        try:
            if path.is_file() and path.stat().st_size:
                continue
        except OSError:
            pass
        results.append(key)
    return results


def inspect(asr, tts, *, full=True):
    failures = {"asr": missing(asr, CORE_ASR), "tts": missing(tts, CORE_TTS)}
    packs, errors = voicepack.scan(tts)
    if voicepack.managed(tts):
        if not packs:
            failures["tts"].append("Voices/*.voma")
        if not any(p.meta["kind"] == "kokoro" for p in packs.values()) and not (tts / KOKORO / "voices.bin").is_file():
            failures["tts"].append("Voices/kokoro_*.voma")
    elif not (tts / KOKORO / "voices.bin").is_file():
        failures["tts"].append("voma-v1.json")
    if full:
        failures["tools"] = missing(asr, ASR_TOOLS) + missing(tts, TTS_TOOLS)
        failures["plugins"] = [x[0] for x in errors]
    return failures


def validate_release(root=paths.ROOT, *, hashes=False, cancel=None):
    """Ignore voice changes, preferences and all files outside the installed manifest."""
    manifest = root / "portable.json"
    if not manifest.is_file():
        return []
    inventory = json.loads(manifest.read_text(encoding="utf-8"))
    errors = []
    for key, record in inventory["files"].items():
        if cancel is not None and cancel.is_set():
            break
        if key.lower().endswith(".voma"):
            continue
        loc = root / key
        try:
            if (not loc.resolve().is_relative_to(root.resolve()) or not loc.is_file()
                    or loc.stat().st_size != record["bytes"] or (hashes and voicepack.checksum(loc) != record["sha256"])):
                errors.append(key)
        except OSError:
            errors.append(key)
    return errors
