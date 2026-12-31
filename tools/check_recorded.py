"""Replay the five published SenseVoice recordings in real time. No microphone or Codex input."""
from __future__ import annotations

import json
from pathlib import Path
import sys
from threading import Event
from time import perf_counter as clock, sleep
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
REPLIES = {"zh": "收到，我听清楚了。", "en": "I can hear you clearly.",
           "ja": "はい、聞こえます。", "ko": "네, 잘 들려요.", "yue": "我聽到你講嘢啦。"}


def run():
    import numpy as np
    import soxr
    from dot.audio import Capture, Endpoint, candidates, use_virtual_audio
    use_virtual_audio()
    from dot.controller import Controller
    from dot.engines import SENSE
    from dot.settings import Settings

    root = ROOT / "reports"
    root.mkdir(exist_ok=True)
    metadata = json.loads((root / "final.json").read_text(encoding="utf-8"))
    delay = metadata["input_ms"] / 1000
    device = candidates("input", "")[0]
    capture_rate = device.rate
    step = capture_rate // 100
    ready = Event()
    done = Event()
    events = {}

    def callback(name, value):
        if name in ("user", "timing", "audio_error", "done", "spoken", "native"):
            events[name] = value
        if name == "warm":
            ready.set()
        if name == "done":
            done.set()

    class LocalReply:
        active = False

        def turn(self, text, *, request_handler, ready, cancelled, casual, fast_tier):
            assert not casual and not fast_tier
            ready(clock())
            sleep(.4)
            reply = REPLIES[lang]
            ctrl._codex_event("answer", (reply, clock()))
            return reply

        def cancel(self):
            pass

        def close(self):
            pass

    ctrl = Controller(Settings(continuous=False), callback, silent_test=True)
    ctrl.codex.close()
    ctrl.codex = LocalReply()
    rows = []
    output = {"source": "SenseVoice 2024-07-17 / test_wavs, five unchanged speech recordings",
              "method": "Real-time 10 ms chunks, local fixed reply, virtual playback, no network",
              "capture_rate": capture_rate, "input_ms": delay * 1000,
              "input_timing": "Reused measured input latency from final.json. Does not open the microphone.",
              "reference": "Full-file text from the same ASR. Agreement measures segmentation, not accuracy.",
              "rows": rows}
    try:
        ctrl.warm()
        assert ready.wait(75), events
        output["cuda"] = ctrl.gpu
        output["preloaded_engines"] = sorted(ctrl.synth.engines)
        for lang in REPLIES:
            with wave.open(str(SENSE / "test_wavs" / (lang + ".wav"))) as f:
                assert f.getnchannels() == 1 and f.getsampwidth() == 2
                x = np.frombuffer(f.readframes(f.getnframes()), "<i2").astype("f") / 32768
                rate = f.getframerate()
            ref = ctrl.predictor.submit(ctrl.rec.decode, soxr.resample(x, rate, 16000)).result()
            signal = np.pad(soxr.resample(x, rate, capture_rate), (capture_rate // 4, capture_rate * 2))
            last = int(np.flatnonzero(np.abs(signal) > .012 * np.max(np.abs(signal)))[-1]) / capture_rate
            for silence in (320, 480, 672):
                events.clear()
                done.clear()
                task = ctrl._new_job("listen")
                assert task
                vad = Endpoint(silence, on_candidate=lambda audio: ctrl._predict(task, audio))
                stream = soxr.ResampleStream(capture_rate, 16000, 1, dtype="float32", quality="LQ")
                start = clock()
                for pos in range(0, len(signal)-step, step):
                    deadline = start + (pos+step) / capture_rate + delay
                    sleep(max(0., deadline - clock()))
                    result = vad.feed(stream.resample_chunk(signal[pos:pos+step]))
                    if result is not None:
                        break
                assert result is not None, lang
                cutoff = clock()
                endpoint = (cutoff - start - last) * 1000
                row = {"language": lang, "file_seconds": round(len(x) / rate, 3),
                       "silence_ms": silence, "offset_from_last_signal_ms": round(endpoint, 1),
                       "before_recording_end": bool(endpoint < 0)}
                rows.append(row)
                if endpoint < 0:
                    ctrl._complete(task, "cancel")
                    print("Earlier phrase detected", row, flush=True)
                    continue
                ctrl.audio.post(ctrl._transcribe, task, Capture(result[0], start + last, delay))
                assert done.wait(30) and events["done"][0] == "ok", events.get("done")
                text, detected = events["user"]
                normal = lambda s: "".join(c for c in s.casefold() if c.isalnum())
                row.update(detected=detected, input_chars=len(text), reply_chars=len(REPLIES[lang]),
                           same_as_full_file=normal(text) == normal(ref.text),
                           language_match=detected == lang, timing=events["timing"],
                           local_ms=round((ctrl.player.first-start-last)*1000 - events["timing"]["codex"], 1),
                           output_underruns=ctrl.player.underruns, max_queue_gap_ms=round(ctrl.player.max_gap_ms, 1))
                print(lang, row, flush=True)
                break
        (root / "recorded.json").write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        assert {r["language"] for r in rows if r.get("language_match")} == set(REPLIES)
    finally:
        ctrl.close()


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    run()
