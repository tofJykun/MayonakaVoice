"""Replay a synthetic request into the app pipeline, using only a new ephemeral Codex session."""
from __future__ import annotations

from pathlib import Path
import sys
from time import perf_counter as now, sleep
from threading import Event
import json
import re

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def run(voice="kokoro:3", long_reply=False, inline=False):
    from dot.controller import Controller
    from dot.settings import Settings
    from dot.audio import Capture, Endpoint, use_virtual_audio
    use_virtual_audio()
    import soxr
    import numpy as np
    warm, init, done = Event(), Event(), Event()
    log = {}
    def handle(name, obj):
        if name == "warm":
            warm.set()
        if name == "initialized":
            init.set()
        if name in ("phase", "user", "spoken", "answer", "timing", "network_error", "audio_error", "done", "warm"):
            print(name, str(obj)[:180], flush=True)
            log[name] = obj
        if name == "done":
            done.set()

    ctrl = Controller(Settings(voice=voice, continuous=False), handle, silent_test=True)
    try:
        ctrl.start()
        assert warm.wait(60) and init.wait(20)
        ctrl.codex.ephemeral = True
        log["transport"] = ctrl.codex.mode
        if long_reply or inline:
            sentence = ("不换行不加标点，连着写三遍，今天天气很好适合散步。" if inline else
                        "请只重复三遍今天天气很好适合散步，不要加标点和其他内容。")
            expected = "今天天气很好适合散步" * 3
            assert len(sentence) <= 30 and len(expected) == 30
        else:
            sentence, expected = "请你只回复四个字，语音就绪。", "语音就绪"
        # Fail closed if ASR changes the instruction, even though no microphone is opened.
        original_turn = ctrl.codex.turn
        def fixed_test_turn(text, **kwargs):
            normalize = lambda s: re.sub(r"[\W_]", "", s)
            if normalize(text) != normalize(sentence) or ctrl.codex.selected or not ctrl.codex.ephemeral:
                raise RuntimeError("The live probe only permits the fixed prompt in a new temporary chat.")
            return original_turn(text, **kwargs)
        ctrl.codex.turn = fixed_test_turn
        # Render on the same thread that initializes and owns the CUDA engine.
        rendered, ready = [], Event()
        def render():
            rendered.append(ctrl.synth.speak(sentence, "kokoro:3"))
            ready.set()
        ctrl.audio.post(render)
        assert ready.wait(10)
        y, sr = rendered[0]
        x = np.pad(soxr.resample(y, sr, 16000), (4800, 24000))
        end = int(np.flatnonzero(np.abs(x) > np.max(np.abs(x)) * .012)[-1])
        task = ctrl._new_job("listen")
        v = Endpoint(320, on_candidate=lambda xs:ctrl._predict(task,xs))
        origin = now()
        for n in range(0, len(x)-160, 160):
            due = origin + (n+160)/16000 + .022
            sleep(max(0, due - now()))
            found = v.feed(x[n:n+160])
            if found is not None:
                break
        assert found is not None
        lag = (n+160-end) / 16000 + .022
        assert 0 <= lag < .9, lag
        ctrl.audio.post(ctrl._transcribe, task, Capture(found[0], origin+end/16000, .022))
        assert done.wait(120), "No Codex reply"
        assert log["done"][0] == "ok" and log["timing"]["mic"]
        log["expected"] = expected
        log["content_match"] = (re.sub(r"[\W_]", "", log["answer"]) == expected)
        log["spoken_match"] = (re.sub(r"[\W_]", "", log["spoken"]) == expected)
        log["chars_in"] = len(sentence)
        log["chars_out"] = len(log["answer"])
        log["device_delay"] = ctrl.player.last_latency
        log["host_api"] = ctrl.player.current.key.partition("|")[0]
        log["cold_thread"] = True
        log["output_underruns"] = ctrl.player.underruns
        log["max_queue_gap_ms"] = round(ctrl.player.max_gap_ms, 1)
        log["independent_local_ms"] = round(1000*(ctrl.player.first - origin - end/16000) - log["timing"]["codex"],1)
        log["test_input"] = sentence
        log["test_method"] = "synthetic speech with a 22 ms input buffer, ephemeral Codex thread, virtual playback"
        name = voice.replace(":", "-") + ("-inline" if inline else "-long" if long_reply else "")
        (ROOT/"reports").mkdir(exist_ok=True)
        (ROOT/f"reports/pipeline-{name}.json").write_text(json.dumps(log, ensure_ascii=False, indent=2),encoding="utf-8")
        assert log["content_match"] and 0 < log["independent_local_ms"] <= 1500, log
        if inline:
            assert log["spoken_match"], log
    finally:
        ctrl.close()


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    run(sys.argv[1] if len(sys.argv)>1 else "kokoro:3", "--long" in sys.argv, "--inline" in sys.argv)
