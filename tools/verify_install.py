"""Verify installed models, components and all selectable .voma files without making network requests."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dot import components, dependencies, voicepack
from dot.paths import ASR_HOME, TTS_HOME
from tools.install_models import PACKS
from tools.install_voices import ASSETS
from tools.evidence import voice_id

MODEL_PACKS = ("sensevoice", "silero", "xasr", "speaker", "kokoro", "melo", "cantonese", "supertonic")


def inspect_voices(home):
    """Verify payloads, including the model bytes that the quick header scan defers."""
    voicepack.clear()
    packs, rejected = voicepack.scan(home)
    errors = [f"{name} {reason}" for name, reason in rejected]
    valid = []
    counts = Counter()
    size = 0
    for key, pack in packs.items():
        try:
            path = pack.verify()
            if pack.meta.get("embedding"):
                pack.vector()
            if pack.key != key or not path.resolve().is_relative_to(voicepack.folder(home).resolve()):
                raise ValueError("Unexpected voice file location or identifier")
            counts[pack.meta["kind"]] += 1
            size += path.stat().st_size
            if pack.meta["kind"] != "service":
                valid.append(key)
        except (OSError, ValueError, KeyError) as error:
            errors.append(f"{key} {error}")
    catalog = voicepack.list_voices(home)
    if set(valid) != set(catalog) or set(voicepack.list_voices(home, True, True)) != set(packs):
        errors.append("Selectable voice list differs from the verified plug-ins")
    return dict(voice_count=len(valid), families=dict(sorted(Counter(
                    key.partition(":")[0] for key in valid).items())),
                file_count=sum(counts.values()), kind_counts=dict(counts),
                bytes=size, errors=errors, offline={k:voice_id(packs[k]) for k in sorted(valid)})


def verify(asr, tts, *, full=True, gpu=True, release=None):
    report = inspect_voices(tts)
    checks = dependencies.inspect(asr, tts, full=full)
    errors = report["errors"]
    for role, missing in checks.items():
        errors.extend(f"{role}/{item}" for item in missing)
    if release:
        errors.extend(dependencies.validate_release(release, hashes=True))
    # Portable installs use the release manifest. Source installs additionally
    # retain local file lists for the original ASR and TTS archives.
    report["packs"] = {}
    for key in MODEL_PACKS:
        home = asr if key in ("sensevoice", "silero", "xasr", "speaker") else tts
        stamp = home / (key + ".json")
        if not stamp.exists() and (release or not full):
            continue
        try:
            doc = json.loads(stamp.read_bytes())
            if doc["sha256"] != PACKS[key][3] or not doc["files"]:
                raise ValueError("Archive stamp mismatch")
            for rel, expected in doc["files"].items():
                path = components.within(home, rel.replace("\\", "/"))
                if not path.is_file() or voicepack.checksum(path) != expected:
                    errors.append(f"{key}/{rel}")
            report["packs"][key] = len(doc["files"])
        except (KeyError, TypeError, ValueError, OSError) as exc:
            errors.append(f"{key} {exc}")
    encoder = tts / "rvc/contentvec.onnx"
    if not encoder.is_file() or voicepack.checksum(encoder) != ASSETS["contentvec"][-1]:
        errors.append("rvc/contentvec.onnx")
    types = (["languages"] if full else []) + (["gpu"] if gpu else [])
    packages = [p for p in components.catalog() if p["category"] in types]
    report["missing_plugins"] = [p["key"] for p in components.missing(tts, kinds=types, hashes=True)]
    report["component_files"] = sum(len(p["files"]) for p in packages)
    report["ok"] = bool(report["voice_count"] and not errors and not report["missing_plugins"])
    return report


def run():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--release", type=Path, help="Unpacked MayonakaVoice directory")
    ap.add_argument("--stock", action="store_true", help="Skip the optional language and GPU download checks")
    ap.add_argument("--cpu", action="store_true", help="Skip the optional GPU file checks")
    ap.add_argument("--output", default="installed.json")
    args = ap.parse_args()
    asr, tts = ASR_HOME, TTS_HOME
    if args.release:
        if not (args.release / "portable.json").is_file():
            ap.error("No portable.json in the specified folder")
        asr = args.release / "Runtime/SherpaONNX-ASR"
        tts = args.release / "Runtime/SherpaONNX-TTS"
    result = verify(asr, tts, full=not args.stock, gpu=not (args.stock or args.cpu), release=args.release)
    folder = ROOT / "reports"
    folder.mkdir(exist_ok=True)
    path = folder / args.output
    if path.resolve().parent != folder.resolve() or path.suffix != ".json":
        ap.error("Output should be a JSON filename")
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False)+"\n", encoding="utf-8")
    print("Verified", result["file_count"], "plug-ins,", result["voice_count"], "offline voices,",
          sum(result["packs"].values()), "archive files,", result["component_files"], "component files.")
    if not result["ok"]:
        print("Errors", result["errors"][:12], "Missing", result["missing_plugins"])
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
