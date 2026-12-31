"""Replay short requests at natural speed through MayonakaVoice's capture and playback workers.

No live conversation, physical devices or network. The complete player queue runs
on a 10 ms virtual clock with an explicit simulated device delay.
"""
from __future__ import annotations

import argparse
import ctypes
from datetime import datetime, timezone
import faulthandler
import hashlib
from pathlib import Path
import json
import sys
import threading
from time import perf_counter as clock, process_time, sleep
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dot.resources import load_numpy
np = load_numpy()
import soxr

from bench import ROOT, INPUTS, MORE_INPUTS, ANSWERS, MORE_ANSWERS, VOICES
from dot.controller import Controller
from dot.runtime import available_commit_mib, configure_speech, asr_threads
from dot.settings import Settings, valid_pause_ms


def process_memory():
    # Windows x64 PROCESS_MEMORY_COUNTERS_EX, including the initial DWORD pair.
    buf = (ctypes.c_ulonglong * 10)()
    buf[0] = ctypes.sizeof(buf)
    if not ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1), ctypes.byref(buf), buf[0]):
        raise OSError("Cannot sample the test process")
    return {"private_mib": buf[9] >> 20, "working_set_mib": buf[2] >> 20}


def prepare():
    """Render the fixed input once so it doesn't warm up the output engine."""
    from dot.engines import Synthesizer
    engine = Synthesizer()
    signals = {}
    for i, text in enumerate(INPUTS + MORE_INPUTS):
        y, sr = engine.speak(text, "kokoro:0" if text.isascii() else "kokoro:3", 1.04)
        signals[f"wave{i}"] = y
        signals[f"rate{i}"] = sr
        signals[f"text{i}"] = text
    folder = ROOT / ".work"
    folder.mkdir(exist_ok=True)
    np.savez(folder / "paced-inputs.npz", **signals)
    print("Prepared", len(INPUTS + MORE_INPUTS), "fixed synthetic inputs")


class Replay:
    """A sounddevice input stream with fixed, two-channel 10 ms chunks."""
    def __init__(self, *, callback, samplerate, channels, **kwargs):
        self.callback = callback
        self.rate = samplerate
        self.step = self.rate // 100
        self.buffer = np.repeat(self.samples[:, None], channels, axis=1)
        self.stopped = threading.Event()
        self.active = False
        self.thread = threading.Thread(target=self.pump, daemon=True)

    def start(self):
        self.active = True
        self.thread.start()

    def pump(self):
        origin = clock()
        stamps = SimpleNamespace(currentTime=100., inputBufferAdcTime=100.-self.latency-self.step/self.rate)
        flags = SimpleNamespace(input_overflow=False)
        type(self).endpoint = origin + self.last
        for pos in range(0, len(self.buffer)-self.step, self.step):
            due = origin + (pos+self.step)/self.rate + self.latency
            if self.stopped.wait(max(0., due-clock())):
                return
            self.callback(self.buffer[pos:pos+self.step], self.step, stamps, flags)
        self.active = False

    def abort(self, **kw):
        self.stopped.set()
        self.active = False

    def close(self, **kw):
        self.abort()
        self.thread.join(1)


def run(args):
    configure_speech(reserve_gpu=args.reserve_gpu, adaptive_memory=True)
    # audio imports the inference engine. The production app configures GPU
    # reservation first, before any CUDA provider can be mapped.
    from dot import audio
    audio.use_virtual_audio()
    inputs, answers = INPUTS + MORE_INPUTS, ANSWERS + MORE_ANSWERS
    assert len(inputs) == len(answers) and max(map(len, inputs+answers)) <= 30
    reports = ROOT / "reports"
    reports.mkdir(exist_ok=True)
    if args.input_ms is None:
        # Measured WASAPI input latency on the reference machine. For a different
        # device, supply --input-ms so the replay uses its actual latency.
        args.input_ms = 22.
    if not 0 <= args.input_ms <= 300:
        raise ValueError("Invalid input latency")
    Replay.latency = args.input_ms / 1000
    device = audio.candidates("input", "")[0]
    rate = device.rate
    rows = []
    origin = clock()
    from tools.evidence import runtime_id
    output = {"started_utc": datetime.now(timezone.utc).isoformat(), "completed": False, "runtime_id":runtime_id(),
              "method": "10 ms real-time replay at input device rate, fixed reply after an excluded 400 ms wait, "
                        "full capture and playback queues, 22 ms virtual output clock, no devices or Codex service",
              "capture_rate": rate, "input_ms": args.input_ms, "silence_ms": args.silence,
              "casual":args.casual, "reserve_gpu":args.reserve_gpu, "adaptive_memory":True,
              "asr_threads":asr_threads(),
              "last_signal": "last input sample above 1.2% of peak, including the driver's input delay",
              "rows": rows}
    target = reports / args.output
    assert target.resolve().parent == reports.resolve() and target.suffix == ".json"
    def save():
        output["elapsed_seconds"] = round(clock()-origin, 2)
        tmp = target.with_suffix(".json.part")
        tmp.write_text(json.dumps(output, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
        tmp.replace(target)

    def verify_headroom():
        remaining = available_commit_mib()
        if remaining < 1824:
            save()
            raise RuntimeError(f"Paused benchmark to preserve system memory ({remaining} MiB commit left)")
    ready, done, rendered = threading.Event(), threading.Event(), threading.Event()
    events = {}

    def callback(name, value):
        if name in ("user", "spoken", "timing", "warm", "audio_error", "network_error", "done"):
            events[name] = value
        if name == "warm":
            ready.set()
        if name == "done":
            done.set()

    class LocalReply:
        active = False

        def turn(self, text, *, request_handler, ready, cancelled, casual, fast_tier):
            assert casual == args.casual and not fast_tier
            assert "[[v" not in text and "MayonakaVoice" not in text and "指南" not in text
            self.sent = clock()
            ready(self.sent)
            sleep(.4)
            self.received = clock()
            reply = answers[index]
            ctrl._codex_event("answer", (reply, self.received))
            return reply

        def cancel(self):
            pass

        def close(self):
            pass

    cfg = Settings(continuous=False, silence_ms=args.silence,casual=args.casual, reserve_gpu=args.reserve_gpu,
                   adaptive_memory=True)
    output["endpoint_ms"] = cfg.endpoint_ms
    ctrl = Controller(cfg, callback, silent_test=True)
    ctrl.codex.close()
    ctrl.codex = LocalReply()
    real_input = audio.sd.InputStream
    audio.sd.InputStream = Replay
    clips = []

    def append_clip(y, hz):
        x = np.pad(soxr.resample(y, hz, rate), (int(.28*rate), 2*rate))
        last = int(np.flatnonzero(np.abs(x) > np.max(np.abs(x))*.012)[-1]) / rate
        clips.append((x, last))

    def make_inputs():
        for text in inputs:
            y, hz = ctrl.synth.speak(text, "kokoro:0" if text.isascii() else "kokoro:3", 1.04)
            append_clip(y, hz)
        rendered.set()

    try:
        if args.prerecorded:
            path = ROOT / ".work/paced-inputs.npz"
            output["input_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
            with np.load(path, allow_pickle=False) as source:
                for i, text in enumerate(inputs):
                    assert str(source[f"text{i}"]) == text
                    append_clip(source[f"wave{i}"], int(source[f"rate{i}"]))
        for voice in args.voices or VOICES:
            verify_headroom()
            print("Loading", voice, "free commit MiB", available_commit_mib(), flush=True)
            ready.clear()
            cfg.voice = voice
            warm_start = clock()
            ctrl.warm()
            assert ready.wait(75), events
            assert events["warm"]["voice"] == voice
            output["tts_threads"] = ctrl.synth.threads
            warm_ms = round(1000 * (clock() - warm_start))
            if args.reserve_gpu and ctrl.gpu:
                raise RuntimeError("Game setting unexpectedly initialized CUDA")
            if not clips:
                ctrl.audio.post(make_inputs)
                assert rendered.wait(90), events
            for index in args.cases if args.cases is not None else range(len(inputs)):
                verify_headroom()
                events.clear()
                done.clear()
                Replay.samples, Replay.last = clips[index]
                Replay.endpoint = None
                print("Begin", voice, index, "free commit MiB", available_commit_mib(), flush=True)
                started, cpu_start = clock(), process_time()
                ctrl.listen()
                assert done.wait(60), events
                cpu_ms = round(1000 * (process_time() - cpu_start), 1)
                elapsed_ms = round(1000 * (clock() - started), 1)
                assert events["done"][0] == "ok" and events["timing"]["mic"], events
                player, mock = ctrl.player, ctrl.codex
                before = mock.sent - Replay.endpoint
                after = player.first - mock.received
                local = round((before+after)*1000, 1)
                row = {"voice": voice, "case": index, "input": inputs[index], "answer": answers[index],
                       "heard": events["user"][0], "language": events["user"][1], "spoken": events["spoken"],
                       "gpu_enabled": ctrl.gpu, "cpu_fallback": ctrl.synth.force_cpu,
                       "output_host": player.current.key.partition("|")[0], "system_mapper": player.last_mapped,
                       "output_closed": player.stream is None, "portaudio_imported": "sounddevice" in sys.modules,
                       "free_commit_mib_after": available_commit_mib(), **process_memory(),
                       "warm_ms": warm_ms, "process_cpu_ms": cpu_ms, "turn_ms": elapsed_ms,
                       "input_to_send_ms": round(before*1000, 1), "reply_to_audio_ms": round(after*1000, 1),
                       "local_ms": local, "timing": events["timing"],
                       "output_underruns": player.underruns, "max_queue_gap_ms": round(player.max_gap_ms, 1),
                       "pass": bool(before >= 0 and after > 0 and local <= 1500 and events["user"][0])}
                rows.append(row)
                print(voice, index, local, "ms", "gap", row["max_queue_gap_ms"], "ms",
                      "OK" if row["pass"] else "CHECK", flush=True)
                save()
    finally:
        ctrl.close()
        audio.sd.InputStream = real_input
    output["completed"] = True
    save()
    return int(not rows or not all(r["pass"] and r["output_underruns"] == 0 and
                                   r["max_queue_gap_ms"] == 0 for r in rows))


if __name__ == "__main__":
    faulthandler.enable()
    parser = argparse.ArgumentParser()
    parser.add_argument("--silence", type=int, default=0, help="0 for automatic, or 200–3000 milliseconds")
    parser.add_argument("--casual",action="store_true")
    parser.add_argument("--reserve-gpu",action="store_true",help="Apply the app's game setting before loading any engines")
    parser.add_argument("--input-ms",type=float,help="Measured input latency in ms (default 22)")
    parser.add_argument("--output", default="paced.json")
    parser.add_argument("--cases", type=int, nargs="+", choices=range(len(INPUTS + MORE_INPUTS)))
    parser.add_argument("voices", nargs="*")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--prepare", action="store_true", help="Save fixed synthetic samples to .work")
    group.add_argument("--prerecorded", action="store_true", help="Use only samples created by --prepare")
    options = parser.parse_args()
    if not valid_pause_ms(options.silence):
        parser.error("--silence must be 0 or 200–3000 milliseconds")
    if options.prepare:
        prepare()
    else:
        sys.exit(run(options))
