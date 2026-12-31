"""Generated speech replay through the production queues and a simulated sound card."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from time import perf_counter as now, sleep

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

INPUTS = [
    "请帮我看看这段代码。",
    "下周三上午请提醒我去图书馆归还上个月借的那两本参考书。",
    "请用一句话告诉我今天的工作计划有哪些需要特别注意的地方。",
    "Could you check my code?",
    "请帮我检查 Python 代码。",
    "请检查一下这个项目里面最新修改的这三个文件有没有明显的错误。",
]
ANSWERS = [
    "可以，我先看看代码。",
    "我会在下周三上午提醒你归还图书馆的两本参考书。",
    "今天先完成报告，然后检查数据，最后安排明天的会议。",
    "Sure, I can help with that.",
    "可以，我来检查 Python 代码。",
    "这三个文件我都检查过了，目前还没有发现明显的问题，可以继续。",
]
VOICES = ["kokoro:3", "rvc:tianyi", "rvc:miku", "rvc:miku_soft", "rvc:teto", "rvc:mambo", "bvp:kobe", "melo:0"]
MORE_INPUTS = [
    "现在几点了？",
    "怎么才能让这个语音助手听懂我说的一整句中文和英文混合的指令",
    "请介绍一下机器学习。",
    "Could you read this out loud?",
    "请把这个文件转成 PDF。",
    "我应该怎么做才能在电脑上面同时打开两个不同的项目进行对比呢",
]
MORE_ANSWERS = [
    "现在是上午十点半。",
    "只需用平常说话的语速把两种语言放在同一句话里就可以直接识别",
    "机器学习让计算机从数据中发现规律，并用它做出预测。",
    "I can read this out loud now.",
    "好的，我会把文件转换成 PDF 格式。",
    "先在当前窗口里打开一个项目再新建窗口打开另外一个项目就行了",
]
NATIVE = [
    ("ja", "こんにちは。", "こんにちは。今日はいい天気ですね。"),
    ("ja", "明日の会議について教えてください。", "明日の会議は午前十時から始まります。"),
    ("ko", "안녕하세요.", "안녕하세요. 반갑습니다."),
    ("ko", "오늘 저녁에는 어떤 음식을 먹을까요?", "오늘은 따뜻한 국수를 드셔 보세요."),
    ("yue", "你好，今日天气几好呀。", "我哋今晚一齊去食飯啦。"),
    ("yue", "今晚我哋一齊去邊度食飯呀？", "我哋可以去附近嗰間餐廳食飯。"),
]


def run(args):
    import numpy as np
    import soxr
    from dot.engines import Recognizer, Synthesizer, RATE, CUDA
    from dot.audio import Endpoint, Player, probe_input, use_virtual_audio
    use_virtual_audio()
    from dot.speech_text import for_speech, speech_plan, correct, word_costs
    inputs = INPUTS + (MORE_INPUTS if args.extended else [])
    answers = ANSWERS + (MORE_ANSWERS if args.extended else [])
    if args.native:
        inputs = [r[1] for r in NATIVE]
        answers = [r[2] for r in NATIVE]
    assert len(inputs) == len(answers) and max(map(len, inputs + answers)) <= 30
    word_costs()
    out_dir = ROOT / "reports"
    out_dir.mkdir(exist_ok=True)
    player = Player(silent_test=True)
    player.open()
    dev, input_latency, blocks = probe_input()
    print("CUDA", CUDA, "input", input_latency, "output", player.stream.latency, flush=True)
    rec = Recognizer()
    rec.warm()
    synth = Synthesizer()
    examples = []
    for i, txt in enumerate(inputs):
        if args.native:
            lang = NATIVE[i][0]
            key = {"ja":"supertonic:4","ko":"supertonic:0","yue":"yue:0"}[lang]
            y, sr = synth.speak(txt, key, 1.04, lang=lang)
        else:
            y, sr = synth.speak(txt, "kokoro:0" if txt.isascii() else "kokoro:3", 1.04)
        x = soxr.resample(y, sr, dev.rate)
        x = np.pad(x, (int(.28 * dev.rate), dev.rate * 2))
        energy_end = np.flatnonzero(np.abs(x) > np.max(np.abs(x)) * .012)[-1] / dev.rate
        examples.append((x, energy_end))
    meta = {"cuda": CUDA, "silence_setting_ms": args.silence, "input_ms": input_latency * 1e3,
            "output_reported_ms": player.stream.latency * 1e3, "input_blocks": len(blocks),
            "input_source": ("Native voice" if args.native else "Kokoro") +
                            " replay at device rate, last sample above 1.2% of peak",
            "output_method": "virtual callback clock plus first nonquiet sample offset, no hardware",
            "excludes": "Codex service wait, GPU cold start and optional human transcript review",
            "rows": []}
    try:
        for voice in args.voices or (["kokoro:3"] if args.native else VOICES):
            tick = now()
            synth.speak("语音已经准备好了。", voice)
            synth.speak("我们现在开始。", voice)
            print("Primed", voice, round(now()-tick, 2), flush=True)
            for run in range(args.runs):
                i = run % len(examples)
                x, end = examples[i]
                v = Endpoint(args.silence)
                rs = soxr.ResampleStream(dev.rate, RATE, 1, dtype="float32", quality="LQ")
                n = int(np.median(blocks))
                found = None
                for pos in range(0, len(x)-n, n):
                    tick = now()
                    found = v.feed(rs.resample_chunk(x[pos:pos+n]))
                    if found is not None:
                        break
                if found is None:
                    raise RuntimeError(f"No speech detected in {i}")
                endpoint = (pos+n) / dev.rate - end + input_latency + now() - tick
                tick = now()
                result = rec.decode(found[0])
                heard = correct(result.text)
                asr = now()-tick
                tick = now()
                speech = for_speech(answers[i])
                piece, chosen, lang = speech_plan(speech, voice, hint=result.language, fast=synth.using_gpu)[0]
                audio, sr = synth.speak(piece, chosen, lang=lang)
                tts = now()-tick
                player.enqueue(audio, sr, first=True)
                deadline = now() + 2
                while player.first is None and now() < deadline:
                    sleep(.001)
                if not player.first:
                    raise RuntimeError("No audible sample in output")
                playback = player.first - tick - tts
                player.stop()
                total = endpoint + asr + tts + playback
                row = {"voice": voice, "case": i, "text": inputs[i], "heard": heard,
                       "language": result.language, "reply": answers[i], "first_chunk": piece, "played_as": chosen,
                       "gpu_enabled": synth.using_gpu, "cpu_fallback": synth.force_cpu,
                       "conversion_backend": (synth.converter.provider
                                              if chosen.startswith(("rvc:", "openvoice:")) else None),
                       "endpoint_ms": round(endpoint*1e3, 1), "asr_ms": round(asr*1e3, 1),
                       "tts_ms": round(tts*1e3, 1), "play_ms": round(playback*1e3, 1),
                       "local_ms": round(total*1e3, 1), "premature": bool(endpoint < 0),
                       "pass": bool(0 <= endpoint and 0 <= playback and total <= 1.5 and heard)}
                meta["rows"].append(row)
                if args.native:
                    row["expected_language"] = NATIVE[i][0]
                    row["pass"] &= result.language == NATIVE[i][0] and lang == NATIVE[i][0]
                print(voice, i, heard, [row[k] for k in ("endpoint_ms","asr_ms","tts_ms","play_ms","local_ms")],
                      "OK" if row["pass"] else "CHECK", flush=True)
                (out_dir / args.output).write_text(json.dumps(meta, indent=2, ensure_ascii=False),encoding="utf-8")
    finally:
        player.close()
        rec.close()
        if synth.converter:
            synth.converter.close()
    return 0 if meta["rows"] and all(r["pass"] for r in meta["rows"]) else 1


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    p = argparse.ArgumentParser()
    p.add_argument("--silence", type=int, default=320)
    p.add_argument("--extended", action="store_true")
    p.add_argument("--native", action="store_true", help="Test Japanese, Korean and Cantonese voice routing")
    p.add_argument("--runs", type=int, default=len(INPUTS))
    p.add_argument("--output", default="bench.json")
    p.add_argument("voices", nargs="*")
    raise SystemExit(run(p.parse_args()))
