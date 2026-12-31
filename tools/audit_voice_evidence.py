"""Inventory local evidence. Neither speech nor voice embeddings are exported."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dot.paths import TTS_HOME
from dot.provenance import ADAPTED, adapted, evidence
from dot import voicepack

SOURCE = ROOT / ".work/speech-pages"


def inventory(home=TTS_HOME):
    packs, rejected = voicepack.scan(home)
    if rejected:
        raise ValueError(f"Check the voice folder first ({len(rejected)} rejected)")
    rows = []
    for key, pack in sorted(packs.items()):
        status = evidence(key, metadata=pack.meta)
        if not status:
            continue
        family = key.partition(":")[0]
        mode = {"profile": "speech features", "openvoice": "speech features",
                "niao": "concatenated", "rvc": "community", "sovits": "community",
                "gsv": "community", "bvp": "community"}[family]
        if adapted(key, pack.meta):
            mode = "speaker adaptation"
        row = dict(key=key, name=pack.meta["zh"], method=mode, status=status,
                   file_sha256=voicepack.checksum(pack.verify()), verified_languages=[],
                   requires_new_material=family in {"openvoice", "profile"}, requires_holdout=True)
        if "reference_seconds" in pack.meta:
            row["seconds"] = pack.meta["reference_seconds"]
        if "reference_clips" in pack.meta:
            row["clips"] = pack.meta["reference_clips"]
        if key.startswith("profile:translate_"):
            row["source"] = "Google Translate web speech"
        if mode == "speaker adaptation":
            row["requires_new_material"] = True
            row["training_steps"] = pack.meta.get("selected_step")
            for name in ("training_clips","training_seconds","source_sessions"):
                if type(pack.meta.get(name)) in (int,float):
                    row[name] = pack.meta[name]
            if key in ADAPTED:
                handoff=ROOT/".work/training/delivery"/key.split(":",1)[1]/"manifest.json"
                if handoff.is_file():
                    data=json.loads(handoff.read_bytes())
                    if data["sha256"]==row["file_sha256"]:
                        row.update(source=data["source"]["clip_id"],
                            training_steps=data["training"].get("selected_step"),
                            training_seconds=data["partitions"]["train_seconds"])
        rows.append(row)
    return rows


def attach_local_evidence(rows):
    from dot.resources import load_numpy
    np = load_numpy()
    from tools.install_references import VSINGERS
    files = {**{"profile:vs_" + name: bvid for name, _, _, bvid in VSINGERS},
             "profile:cinderella_cn": "BV12j411S7Vt", "profile:worldfood_cn": "BV1zN4y1V7mh"}
    samples = {s["filename"]: s for s in json.loads((SOURCE / "google/reference-check.json").read_bytes())}
    packs, _ = voicepack.scan(TTS_HOME)
    for row in rows:
        key = row["key"]
        if key in files:
            source = files[key]
            with np.load(SOURCE / "spoken" / (source + "-metrics.npz"), allow_pickle=False) as item:
                if not np.allclose(item["vector"].reshape(-1), packs[key].vector().reshape(-1)):
                    raise ValueError("Installed profile changed. Re-audit " + key)
                row.update(seconds=min(24, int(item["seconds"])), source=source)
            if key == "profile:worldfood_cn":
                row["selection_only_seconds"] = 48
        elif key.startswith("profile:google_"):
            item = samples[f"cmn-CN-Wavenet-{key[-1].upper()}.wav"]
            if packs[key].meta["example_sha256"] != item["sha256"]:
                raise ValueError("Installed Google reference changed")
            row.update(seconds=item["duration"], source=item["filename"])
        elif key == "profile:yukari":
            with np.load(SOURCE / "ja/yukari-metrics.npz", allow_pickle=False) as item:
                if not np.allclose(item["vector"].reshape(-1), packs[key].vector().reshape(-1)):
                    raise ValueError("Installed reference changed")
                row.update(seconds=round(float(item["seconds"]), 2), source="AHS dialogue")
        elif key == "openvoice:kobe":
            clips = []
            for name in ("00023", "00025", "00034", "00037"):
                with wave.open(str(ROOT / ".work/vox" / (name + ".wav")), "rb") as w:
                    clips.append(w.getnframes()/w.getframerate())
            row.update(seconds=round(sum(clips), 2), clips=len(clips), source="one interview")
    return rows


if __name__ == "__main__":
    rows = attach_local_evidence(inventory())
    result = dict(verified=0, references=sum(r["method"] == "speech features" for r in rows),
                  adapted=sum(r["method"] == "speaker adaptation" for r in rows),
                  community=sum(r["method"] == "community" for r in rows),
                  spliced=sum(r["method"] == "concatenated" for r in rows), voices=rows)
    (ROOT / "reports/voice-evidence.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for row in rows:
        if row["requires_new_material"]:
            print(row["key"], row.get("seconds"), row["status"])
    print(len(rows), "voices awaiting independent evaluation")
