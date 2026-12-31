"""Repeatable wake-gate regression with synthesized utterances and actual dual ASR."""
from pathlib import Path
import json
import sys
import os

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["DOT_CPU"] = "1"
from dot.resources import load_numpy
np = load_numpy()
import soxr
from dot.engines import Recognizer, Synthesizer
from dot.wake import WakeGate

CASES = [
    ("晓夜", "晓夜，今天天气怎么样？", "send"),
    ("晓夜", "你好，晓夜，请你读一下这份报告。", "send"),
    ("晓夜", "嘿，小夜，帮我检查代码。", "send"),
    ("晓夜", "晓夜。", "armed"),
    ("晓夜", "请你总结一下昨天的进度。", "ignore"),
    ("晓夜", "我刚刚跟小夜说了。", "ignore"),
    ("晓夜", "你认识晓夜吗？", "ignore"),
    ("晓夜", "我今天想吃宵夜。", "ignore"),
    ("晓夜", "宵夜很好吃。", "ignore"),
    ("晓夜", "晓夜的电脑在那边。", "ignore"),
    ("晓夜", "你帮我叫一下晓夜。", "ignore"),
    ("晓夜", "晓夜，不用回答。", "cancel"),
    ("小禾", "小禾，帮我读一下文件。", "send"),
    ("小禾", "我今天去了小河边。", "ignore"),
    ("小禾", "小荷才露尖尖角。", "ignore"),
    ("Mayonaka", "Hey Mayonaka, what time is it?", "send"),
    ("Mayonaka", "Mayonaka, can you help me?", "send"),
    ("Mayonaka", "Please add a period to the end.", "ignore"),
    ("Mayonaka", "Did you call Mayonaka yesterday?", "ignore"),
    ("Mayonaka", "It's a beautiful day.", "ignore"),
    ("Mayonaka", "Hello Mayonaka, please read this.", "send"),
    ("Mayonaka", "Hey Mayonaka, can you hear me?", "send"),
    ("Mayonaka", "That jar has mayonnaise in it.", "ignore"),
    ("Mayonaka", "Hey Monica, can you help me?", "ignore"),
    ("Mayonaka", "He asked Mayonaka for help.", "ignore"),
    ("晓夜", "晓夜，帮我把这句话翻译成英语。", "send"),
    ("晓夜", "你看见小叶了吗？", "ignore"),
    ("晓夜", "今天下班一起去吃宵夜。", "ignore"),
]


def main():
    rec = Recognizer()
    synth = Synthesizer()
    rows = []
    for voice in ("kokoro:3", "kokoro:58", "kokoro:92"):
        for name, utterance, expected in CASES:
            x, sr = synth.speak(utterance, voice, speed=1.04)
            data = np.pad(soxr.resample(x, sr, 16000, quality="HQ"), (3200, 1540))
            prediction = rec.decode(data)
            raw = prediction.text
            decision = WakeGate(name).check(raw, 0, len(x)/sr, prediction.alternate)
            row = dict(voice=voice, name=name, utterance=utterance, transcript=raw, action=decision.state,
                       alternate=prediction.alternate, expected=expected, output=decision.text, matched_by=decision.match)
            if expected != decision.state:
                print("Mismatch", voice, name, raw, expected, "->", decision.state, flush=True)
            rows.append(row)
    rec.close()
    (ROOT / "reports/address.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    correct = sum(row["action"] == row["expected"] for row in rows)
    print("correct", correct, "/", len(rows))
    print("unexpected wake", sum(row["action"] in ("armed","send") and row["expected"] in ("ignore","cancel")
                                 for row in rows))
    return int(correct != len(rows))


if __name__ == "__main__":
    raise SystemExit(main())
