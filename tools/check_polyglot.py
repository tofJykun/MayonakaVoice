"""Save language-by-timbre results. Single-phrase timing excludes VAD, Codex and playback."""
from __future__ import annotations
import argparse
from functools import lru_cache
from pathlib import Path
import json
import sys
from time import perf_counter
import wave
import numpy as np
import soxr
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dot.engines import Recognizer, Synthesizer, TTS_HOME
from dot.library import CUES, recipe
from tools.check_clarity import edit, clean

CASES = {"zh": "今天天气很好。", "en": "How can I help you today?", "ja": "明日は晴れますか？",
         "ko": "오늘은 날씨가 좋아요.", "yue": "今日天氣幾好呀。"}


@lru_cache(maxsize=1024)
def phones(text):
    """Keep lexical phones only. Punctuation and accent markers are not spoken words."""
    from dot.languages import _frontend
    tokens,_ = _frontend("ja")[0].phonemize_with_prosody(clean(text))
    return tuple(p.lower() for p in tokens if p and p[0].isalpha())


def phone_error(expected, heard):
    reference = phones(expected)
    if not reference:
        raise ValueError("The Japanese reference has no phonemes")
    return round(edit(reference,phones(heard) if clean(heard) else ())/len(reference),3)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--voices", nargs="+", default=["rvc:miku", "rvc:tianyi", "rvc:teto", "rvc:mambo",
                        "sovits:milky_green", "bvp:kobe", "gsv:yuezheng_ling", "piper:amy", "cast:eula", "kokoro:3"])
    parser.add_argument("--langs", nargs="+", default=list(CASES))
    parser.add_argument("--save", action="store_true")
    parser.add_argument("--output", default="polyglot.json")
    args = parser.parse_args()
    rec = Recognizer(dual=False)
    synth = Synthesizer()
    rows = []
    for key in args.voices:
        for lang in args.langs:
            text = CASES.get(lang, CUES[lang])
            start = perf_counter()
            x, rate = synth.speak(text, key, 1.08, lang=lang)
            cold = round(1000*(perf_counter()-start))
            start = perf_counter()
            x, rate = synth.speak(text, key, 1.08, lang=lang)
            elapsed = round(1000*(perf_counter()-start))
            ref = clean(text)
            heard, cer = None, None
            if lang in CASES:
                heard = rec.decode(soxr.resample(x, rate, 16000)).text
                cer = round(edit(ref, clean(heard)) / len(ref), 3)
            if args.save:
                dest = ROOT / ".work/listening"
                dest.mkdir(exist_ok=True)
                with wave.open(str(dest / (key.replace(":", "_") + "-" + lang + ".wav")), "wb") as f:
                    f.setparams((1, 2, rate, 0, "NONE", ""))
                    f.writeframes(np.rint(np.clip(x, -1, 1)*32767).astype("<i2").tobytes())
            rows.append(dict(voice=key, language=lang, text=text, decoded=heard, cer=cer, first_ms=cold,
                             warm_ms=elapsed, seconds=round(len(x)/rate, 2), gpu=synth.using_gpu,
                             recipe=recipe(TTS_HOME, key, lang)))
            if lang=="ja":
                rows[-1]["phone_error"]=phone_error(text,heard)
            print(key, lang, cold, elapsed, heard, cer, flush=True)
            (ROOT/"reports"/args.output).write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding="utf-8")
    rec.close()


if __name__ == "__main__":
    main()
