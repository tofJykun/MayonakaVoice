"""Opt-in Windows integration check on the stereo virtual cable only.

Two synthetic non-musical signals go to a single VB-CABLE, while we listen to
one of our own child processes. Never opens a physical endpoint or writes PCM.
Run only when no real call uses VB-CABLE. Not part of the automatic test suite.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter, sleep

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["DOT_CPU"] = "1"
import numpy as np
from dot import audio, process_audio


def endpoints():
    tx, rx = audio.virtual_cable(audio.devices("input"), audio.devices("output"))
    if not tx or not rx or tx.default or rx.default:
        raise RuntimeError("Expected an installed, non-default WASAPI stereo VB-CABLE pair.")
    return tx, rx


def sender(hz):
    tx, _ = endpoints()
    player = audio.Player(tx.key)
    try:
        signal = np.sin(np.arange(tx.rate)*hz*(2*np.pi/tx.rate)) * .036
        signal[:240] *= np.linspace(0., 1., 240)
        signal[-240:] *= np.linspace(1., 0., 240)
        player.open()
        assert player.current.key == tx.key
        print("ready", flush=True)
        if sys.stdin.readline().strip() != "start":
            return
        sleep(.12)
        player.enqueue(signal, tx.rate, first=True)
        player.wait(4)
        print("played", flush=True)
        sleep(.18)
    finally:
        player.close()


def spectrum(blocks, rate):
    wave = np.concatenate(blocks).astype("float64")
    # Robust against device clocks, resampling and small timing offsets.
    n = min(len(wave), int(.25*rate))
    if n < rate//8:
        raise RuntimeError("Insufficient audio")
    peak = np.zeros(2)
    win = np.hanning(n)
    freq = np.fft.rfftfreq(n, d=1/rate)
    for start in range(0, len(wave)-n+1, n//2):
        band = np.abs(np.fft.rfft(wave[start:start+n]*win)) * (4/n)
        peak = np.maximum(peak, [band[np.abs(freq-hz)<10].max() for hz in (713, 1327)])
    return [round(float(a), 6) for a in peak]


def run():
    tx, rx = endpoints()
    children, inputs = [], []
    app, cable = [], []
    try:
        for hz in (713,1327):
            proc = subprocess.Popen([sys.executable, "-X", "utf8", str(Path(__file__).resolve()),
                                     "--virtual-only", "--sender", str(hz)],
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            children.append(proc)
            if proc.stdout.readline().strip() != "ready":
                raise RuntimeError("The test player could not open the virtual cable")
        target = process_audio.identity(children[0].pid)
        if target is None:
            raise RuntimeError("Cannot identify our own probe")
        def record(dest):
            return lambda dev, x, n, times, status: dest.append(x[:,0].copy())
        _, incoming = audio.open_input(rx.key,record(cable))
        inputs.append(incoming)
        start = perf_counter()
        app_dev, stream = audio.open_input(target.key, record(app))
        attach = (perf_counter()-start)*1000
        inputs.append(stream)
        for proc in children:
            proc.stdin.write("start\n")
            proc.stdin.flush()
        for proc in children:
            if proc.wait(timeout=9) or proc.stdout.readline().strip() != "played":
                raise RuntimeError("Test sender failed")
        deadline = perf_counter()+1.
        while stream.active and perf_counter() < deadline:
            sleep(.015)
        closed = not stream.active and stream.error == process_audio.CLOSED
    finally:
        for s in inputs:
            s.abort(ignore_errors=True)
            s.close(ignore_errors=True)
        for proc in children:
            proc.stdin.close()
            proc.wait(timeout=6)
            proc.stdout.close()
    selected = spectrum(app,app_dev.rate)
    mixed = spectrum(cable,rx.rate)
    result = {"time": datetime.now(timezone.utc).isoformat(), "app": selected, "cable": mixed,
              "probes_hz": [713,1327], "app_attach_ms": round(attach,1),
              "api": "WASAPI shared", "target_closed": closed, "default_devices_used": False,
              "ok": closed and min(mixed) > .002 and selected[0] > .002 and selected[1] < selected[0]*.01}
    dest = ROOT / "reports/app-audio.json"
    dest.parent.mkdir(exist_ok=True)
    dest.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(result)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--virtual-only", action="store_true", required=True)
    p.add_argument("--sender", type=int, choices=(713,1327))
    args = p.parse_args()
    if args.sender:
        sender(args.sender)
    else:
        sys.exit(run())
