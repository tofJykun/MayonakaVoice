"""Generate local previews with original spoken lines. No live audio, Codex or network."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import wave
from pathlib import Path

import numpy as np
import soxr

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dot import library, voicepack
from dot.paths import TTS_HOME
from tools.evidence import voice_id, runtime_id
from dot.settings import Settings, voices
from dot.delivery import phrases
from dot.speech_text import for_speech
from dot.runtime import SpeechMemoryLow, available_commit_mib, available_physical_mib
from tools.check_clarity import clean

OUT = ROOT / "samples"
REPORT = ROOT / "reports/voices.json"
SENTENCE = "早上好，新的一天开始了。今天想聊些什么？"
LANGUAGE = {
    "en": ("Hello. What would you like to talk about today?", "英语", "English"),
    "ja": ("おはようございます。今日は何をしましょうか？", "日语", "Japanese"),
    "ko": ("안녕하세요. 오늘은 어떤 이야기를 해 볼까요?", "韩语", "Korean"),
}


def plans():
    zh, en = voices(), voices(True)
    ordered = ("kokoro:3", "kokoro:92", "kokoro:58", "kokoro:0", "melo:0", "niao:geping",
                "gsv:cinderella_cn", "gsv:worldfood_cn", "bvp:kobe", "sovits:milky_green",
                "rvc:mambo", "rvc:tianyi", "gsv:yuezheng_ling", "profile:vs_yanhe", "profile:vs_longya",
                "profile:vs_moke", "rvc:qingxian", "rvc:miku", "rvc:miku_soft", "rvc:teto",
                *(k for k in zh if k.startswith(("rvc:", "profile:", "gsv:", "bvp:"))))
    for key in dict.fromkeys(ordered):
        if key not in zh:
            continue
        family = key.partition(":")[0]
        group = "character" if family in (*library.CONVERTERS, "niao") else "regular"
        lang = library.native_language(key)
        text = SENTENCE if lang == "zh" else LANGUAGE["en"][0]
        yield dict(voice=key, label=zh[key], label_en=en[key], language=lang, group=group,
                   file=key.replace(":", "-")+".wav", text=text)
    if "rvc:miku" in zh:
        for lang, (line, cn, english) in LANGUAGE.items():
            yield dict(voice="rvc:miku", label="初音未来 · "+cn, label_en="Miku · "+english,
                       language=lang, group="native", file=f"miku-{lang}.wav", text=line)


def render(row, rec, synth):
    lang, key, text = row["language"], row["voice"], row["text"]
    cfg = Settings(voice=key, reading_language=lang, cross_language=True, prosody=False)
    plan = [(part, voice, language) for part, voice, language, _, _ in
            phrases(for_speech(text), cfg, lang, fast=synth.using_gpu)]
    if not plan or any(voice != key for _, voice, _ in plan):
        raise ValueError(f"Voice not available for {lang} {key}")
    parts, times = [], []
    for part, voice, code in plan:
        start = time.perf_counter()
        x, sr = synth.speak(part, voice, lang=code)
        parts.append(soxr.resample(x, sr, 24000))
        times.append(round((time.perf_counter()-start)*1000))
    y = np.concatenate(parts)
    if not np.isfinite(y).all() or np.max(np.abs(y)) <= .01 or not .45 < len(y)/24000 < 22:
        raise ValueError("Invalid preview audio")
    transcript = rec.decode(soxr.resample(y, 24000, 16000)).text
    dest = OUT / row["file"]
    part = dest.with_suffix(".wav.part")
    with wave.open(str(part), "wb") as output:
        output.setparams((1, 2, 24000, len(y), "NONE", "not compressed"))
        output.writeframes((np.clip(y, -.99, .99)*32767.).astype("<i2").tobytes())
    part.replace(dest)
    row.update(transcribed=transcript, normalized_match=clean(text) == clean(transcript),
               generation_ms=times, duration=round(len(y)/24000, 2), rate=24000,
               chunks=[t for t, _, _ in plan])
    print(key, lang, row["duration"], transcript, flush=True)


def matches_preview(row, previous, path):
    if not previous or not path.is_file() or any(previous.get(k) != v for k, v in row.items()):
        return False
    with path.open("rb") as f:
        return previous.get("wav_sha256") == hashlib.file_digest(f, "sha256").hexdigest()


def recover(synth, seconds=35):
    # The batch visits many unrelated readers. Their buffers are disposable.
    # Leave the recognizer alive and respect all of the desktop memory checks.
    synth.engines.clear()
    synth.refresh_voices()
    end = time.monotonic() + seconds
    while available_commit_mib() < 3500 or available_physical_mib() < 880:
        if time.monotonic() >= end:
            raise SpeechMemoryLow("Preview batch paused. Run again with --resume.")
        time.sleep(1)


def generate_preview(row, rec, synth):
    if available_commit_mib() < 3000 or available_physical_mib() < 750:
        recover(synth)
    for attempt in range(2):
        try:
            render(row, rec, synth)
            break
        except SpeechMemoryLow:
            if attempt:
                raise
            print("Releasing idle readers before retrying", row["file"], flush=True)
            recover(synth)
    with (OUT / row["file"]).open("rb") as f:
        row["wav_sha256"] = hashlib.file_digest(f, "sha256").hexdigest()


def main():
    from dot.engines import Recognizer, Synthesizer
    ap = argparse.ArgumentParser()
    ap.add_argument("--resume", action="store_true", help="Keep completed independent samples after a low-memory stop")
    args = ap.parse_args()
    OUT.mkdir(exist_ok=True)
    REPORT.parent.mkdir(exist_ok=True)
    completed = {}
    if args.resume and REPORT.exists():
        completed = {r["file"]: r for r in json.loads(REPORT.read_bytes())}
    sequence = list(plans())
    packs,bad = voicepack.scan(TTS_HOME)
    if bad:
        raise RuntimeError("Resolve invalid .voma files before making previews")
    build = runtime_id()
    for row in sequence:
        row["voice_id"] = voice_id(packs[row["voice"]])
        row["runtime_id"] = build
    if len({p["file"] for p in sequence}) != len(sequence):
        raise ValueError("Duplicated preview filename")
    rec, synth = Recognizer(dual=False), Synthesizer()
    try:
        for row in sequence:
            name = row["file"]
            prev = completed.get(name)
            if matches_preview(row, prev, OUT/name):
                continue
            generate_preview(row, rec, synth)
            completed[name] = row
            rows = [completed[p["file"]] for p in sequence if p["file"] in completed]
            tmp = REPORT.with_suffix(".json.part")
            tmp.write_text(json.dumps(rows, indent=2, ensure_ascii=False)+"\n", encoding="utf-8")
            tmp.replace(REPORT)
        print("Ready", len(sequence), "spoken previews")
    finally:
        if synth.converter:
            synth.converter.close()
        rec.close()


if __name__ == "__main__":
    main()
