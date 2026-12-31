"""Timed synthetic input and simulated playback in a disposable real Codex chat."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import re
import sys
from threading import Event
from time import perf_counter as now, sleep

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dot.resources import load_numpy
np = load_numpy()
import soxr

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dot.controller import Controller
from dot.delivery import structured_reply
from dot.settings import Settings
from dot.audio import Capture, Endpoint, use_virtual_audio


QUESTIONS = [
    "什么动物喜欢吃竹子？", "水结冰以后是什么？", "中国的首都是哪里？", "太阳从哪边升起？",
    "你能用一句话鼓励我吗？", "蓝色加黄色是什么颜色？", "地球有几颗天然卫星？",
    "猫喜欢吃什么？", "明天是星期五，今天是星期几？", "春天过后是什么季节？",
]


def main():
    from dot import runtime
    use_virtual_audio()
    from tools.evidence import runtime_id
    build = runtime_id()
    ap = argparse.ArgumentParser()
    ap.add_argument("--fast", action="store_true")
    ap.add_argument("--turns", type=int, default=5)
    ap.add_argument("--offset", type=int, default=0)
    ap.add_argument("--voice", default="kokoro:3")
    ap.add_argument("--model", default="", help="Pick a supported model for this disposable chat only")
    ap.add_argument("--output", default="casual.json")
    args = ap.parse_args()
    dest = ROOT / "reports" / args.output
    if dest.resolve().parent != (ROOT/"reports").resolve() or dest.suffix != ".json":
        ap.error("Choose one JSON filename within reports")
    if args.turns < 1 or args.offset < 0:
        ap.error("The test needs a positive number of turns and a non-negative offset")
    def headroom():
        if runtime.available_commit_mib() < 1550 or runtime.available_physical_mib() < 380:
            raise MemoryError("Stopping the disposable chat to leave resources for the desktop")
    headroom()
    log = {}
    rows = []
    warm, initialized, done = Event(), Event(), Event()
    def event(name, value):
        if name == "warm":
            warm.set()
        if name == "initialized":
            initialized.set()
        if name == "delta" and "first_delta" not in log:
            log["first_delta"] = now()
        if name in ("user", "answer", "spoken", "timing", "done", "fast_unavailable", "network_error", "audio_error"):
            log[name] = value
        if name == "done":
            done.set()
    cfg = Settings(casual=True, casual_model=args.model, fast_tier=args.fast, voice=args.voice,
                   continuous=False, adaptive_memory=True)
    ctrl = Controller(cfg, event, silent_test=True)
    ctrl.codex.ephemeral = True
    allowed = ""
    disposable = ""
    source = ctrl.codex.turn
    def fixed(text, **kwargs):
        nonlocal disposable
        normalize = lambda s: re.sub(r"[\W_]", "", s)
        if (normalize(text) != normalize(allowed) or not ctrl.codex.ephemeral or
                ctrl.codex.selected != disposable or not ctrl.settings.casual):
            raise RuntimeError("ASR or disposable session mismatch. No test message sent.")
        try:
            return source(text, **kwargs)
        finally:
            if not disposable:
                disposable = ctrl.codex.selected
    ctrl.codex.turn = fixed
    try:
        ctrl.start()
        if not warm.wait(100) or not initialized.wait(30):
            raise RuntimeError(str(log))
        for ix in range(args.offset, args.offset + args.turns):
            headroom()
            if runtime_id() != build:
                raise RuntimeError("Application code changed during the test")
            sentence = QUESTIONS[ix % len(QUESTIONS)]
            allowed = sentence
            buffer = []
            ready = Event()
            def render():
                buffer.append(ctrl.synth.speak(sentence, "kokoro:3", 1.06))
                ready.set()
            ctrl.audio.post(render)
            assert ready.wait(30)
            y,sr = buffer[0]
            x = np.pad(soxr.resample(y, sr, 16000), (4800, 20000))
            end = np.flatnonzero(np.abs(x) > .012*np.max(np.abs(x)))[-1]
            log.clear()
            done.clear()
            job = ctrl._new_job("listen")
            detector = Endpoint(cfg.endpoint_ms, on_candidate=lambda a: ctrl._predict(job, a),
                                automatic=cfg.silence_ms == 0)
            start = now()
            found = None
            for pos in range(0, len(x)-160, 160):
                sleep(max(0., start + (pos+160)/16000 + .022 - now()))
                found = detector.feed(x[pos:pos+160])
                if found:
                    break
            if not found:
                raise RuntimeError("No speech endpoint")
            end_time = start + end/16000
            ctrl.audio.post(ctrl._transcribe, job, Capture(found[0], end_time, .022))
            assert done.wait(120)
            row = dict(question=sentence, heard=log.get("user", [""])[0],
                       result=log.get("done", ["timeout"])[0], voice=cfg.voice,
                       endpoint_ms=cfg.endpoint_ms,
                       model=ctrl.codex.model, effort=ctrl.codex.reasoning, thread_tier=ctrl.codex.tier,
                       fast_requested=cfg.fast_tier, fast_supported="fast_unavailable" not in log,
                       reply=log.get("answer", ""), spoken=log.get("spoken", ""), streamed=bool(job.lead),
                       transport=ctrl.codex.mode)
            if row["result"] == "ok" and log.get("timing"):
                row.update(log["timing"])
                row.update(total_ms=round(1000*(ctrl.player.first-end_time)),
                           time_to_delta_ms=round(1000*(log["first_delta"]-job.sent)) if "first_delta" in log else None,
                           underruns=ctrl.player.underruns, max_gap_ms=round(ctrl.player.max_gap_ms,1),
                           backend=ctrl.player.current.key.partition("|")[0])
            else:
                row.update(detail=str(log.get("done", ""))[:180])
            row.update(runtime_id=build, ephemeral=ctrl.codex.ephemeral,
                       adaptive_memory=runtime.adaptive_memory_enabled(), gpu=ctrl.gpu,
                       private_mib=runtime.private_mib(), physical_audio="sounddevice" in sys.modules)
            if row["result"] == "ok" and structured_reply(row["reply"]):
                # None of these fixed questions asks for a machine-readable result.
                row["result"] = "structured_nonanswer"
            rows.append(row)
            print(ix, row["result"], row.get("total_ms"), row.get("local"), row.get("codex"),
                  row.get("reply","")[:50], row.get("detail","")[:120], flush=True)
            from tools.evidence import save
            save(dest,rows)
    finally:
        ctrl.close()
    return int(not rows or any(r["result"] != "ok" or not r.get("total_ms") for r in rows))


if __name__ == "__main__":
    raise SystemExit(main())
