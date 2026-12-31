"""Local tests on the five shipped ASR speech samples and fresh TTS output, no network."""
import sys
import json
import wave
from pathlib import Path
from time import perf_counter as now
import soxr
import numpy as np

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BASE))
from dot.engines import Recognizer, Synthesizer, SENSE
from dot.speech_text import speech_plan, for_speech

EXAMPLES = {"zh":"你好，很高兴见到你。", "en":"Hello, nice to meet you.",
            "ja":"こんにちは。元気ですか？","ko":"안녕하세요. 반갑습니다.",
            "yue":"你好，今日天气几好呀。"}

def run():
    synth = Synthesizer()
    rec = Recognizer()
    rows = []
    try:
        for lang, text in EXAMPLES.items():
            with wave.open(str(SENSE / "test_wavs" / (lang+".wav"))) as f:
                x = np.frombuffer(f.readframes(f.getnframes()),"<i2").astype(np.float32)/32768
                inp = rec.decode(soxr.resample(x,f.getframerate(),16000))
            assert inp.language == lang and inp.text, (lang,inp)
            voice = "kokoro:0" if lang == "en" else "kokoro:3"
            parts = speech_plan(for_speech(text), voice, hint=inp.language)
            assert parts and parts[0][2] == lang, (lang,parts)
            synth.speak(parts[0][0], parts[0][1], lang=lang)
            audio, timing = [],[]
            for part, chosen, language in parts:
                start = now()
                x, rate = synth.speak(part, chosen, lang=language)
                timing.append(round((now()-start)*1000))
                audio.append(x)
            y = np.concatenate(audio)
            result = rec.decode(soxr.resample(y,rate,16000))
            row={"language":lang,"input_language":inp.language, "input_nonempty":bool(inp.text),
                 "reply":text, "voice":parts[0][1], "generation_ms":timing,
                 "round_trip":result.text, "output_lang":result.language,
                 "seconds":round(len(y)/rate,2)}
            print(row,flush=True)
            rows.append(row)
            if lang in ("ja","ko","yue"):
                (BASE / "samples").mkdir(exist_ok=True)
                with wave.open(str(BASE / "samples" / f"ai-{lang}.wav"),"wb") as w:
                    w.setparams((1,2,rate,len(y),"NONE","not compressed"))
                    w.writeframes((np.clip(y,-1,1)*31000).astype("<i2").tobytes())
        (BASE/"reports").mkdir(exist_ok=True)
        (BASE/"reports/languages.json").write_text(json.dumps(rows,indent=2,ensure_ascii=False),encoding="utf-8")
    finally:
        rec.close()


if __name__ == "__main__":
    run()
