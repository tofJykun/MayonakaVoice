"""Replay three known utterances and a synthetic echo via one uninterrupted, paced input."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["DOT_CPU"] = "1"
from dot.resources import load_numpy
np = load_numpy()
import soxr
from dot import audio
from dot.controller import Controller
from dot.runtime import available_commit_mib, available_physical_mib
from dot.settings import Settings


def main():
    if available_commit_mib() < 3500 or available_physical_mib() < 850:
        raise MemoryError("Please retry after memory pressure clears")
    audio.use_virtual_audio()
    start = time.perf_counter()
    def now():
        return round(time.perf_counter()-start, 3)
    report = dict(capture="one 48 kHz virtual stream, 10 ms real-time frames", model="CPU dual ASR and Kokoro",
                  network="local test double", timeline=[], sent=[], opening_count=0)
    events = report["timeline"]
    rate = 48000
    with np.load(ROOT/".work/paced-inputs.npz", allow_pickle=False) as data:
        samples = [soxr.resample(data[f"wave{k}"], int(data[f"rate{k}"]), rate) for k in (0, 6, 8, 3)]
        report["script"] = [str(data[f"text{k}"]) for k in (0, 6, 8, 3)]
    stream_started = threading.Event()
    queued, played, ready, done = (threading.Event() for i in range(4))
    output_start = threading.Event()
    class Stream:
        def __init__(self, *, callback, samplerate, channels, **kw):
            assert samplerate == rate and channels==2
            self.latency=.022
            self.callback=callback
            self.stop=threading.Event()
            self.active=False
            self.thread=threading.Thread(target=self.pump,daemon=True)
        def start(self):
            self.active=True
            report["opening_count"]+=1
            self.thread.start()
        def pump(self):
            block=rate//100
            times=SimpleNamespace(inputBufferAdcTime=99.968,currentTime=100.)
            flags=SimpleNamespace(input_overflow=False)
            deadline=time.perf_counter()
            def emit(x):
                nonlocal deadline
                padded=np.pad(x,(0,(-len(x))%block))
                stereo=np.repeat(padded[:,None],2,axis=1)
                for pos in range(0,len(stereo),block):
                    deadline+=.01
                    if self.stop.wait(max(0.,deadline-time.perf_counter())):
                        return
                    self.callback(stereo[pos:pos+block],block,times,flags)
            def quiet(seconds=.08):
                emit(np.zeros(round(seconds*rate),np.float32))
            stream_started.set()
            quiet(.3)
            for i in (0,1):
                events.append((now(),"input",i))
                emit(samples[i])
                quiet(.86)
            while not output_start.is_set() and not self.stop.is_set():
                quiet()
            if self.stop.is_set():return
            # This would be a valid new utterance if played into an unguarded microphone.
            events.append((now(),"simulated_loudspeaker_echo",3))
            emit(samples[3])
            while not played.is_set() and not self.stop.is_set():
                quiet()
            quiet(.55)
            events.append((now(),"input",2))
            emit(samples[2])
            while not self.stop.is_set():
                quiet()
        def abort(self,**kw):
            self.active=False
            self.stop.set()
        def close(self,**kw):
            self.abort()
            self.thread.join(1)
    def event(tag, value):
        if tag in ("phase","user","done","queued","listen_cycle","listen_fault","audio_error","audio_postponed","timing"):
            events.append((now(),tag,value))
        if tag=="warm":ready.set()
        if tag=="queued" and value==1:queued.set()
        if tag=="phase" and value=="speaking":output_start.set()
        if tag=="listen_cycle" and len(report["sent"])==2:played.set()
        if tag=="listen_cycle" and len(report["sent"])>=3:done.set()
        if tag in ("audio_error","listen_fault","audio_postponed","done"):
            done.set()
    cfg=Settings(casual=True, continuous=True, listen_ahead=True, voice="kokoro:3")
    ctrl=Controller(cfg,event,silent_test=True)
    original=audio.sd.InputStream
    audio.sd.InputStream=Stream
    class Answer:
        active=False
        def close(self):pass
        def cancel(self):pass
        def turn(self,text,*,ready,cancelled,**kwargs):
            report["sent"].append(text)
            n=len(report["sent"])
            ready(time.perf_counter())
            if n==1 and not queued.wait(10):
                raise ValueError("Second utterance did not arrive during the first turn")
            if n>1:time.sleep(.12)
            answer="第一句话已经收到了，现在我会继续听你的下一个问题。" if n==1 else "收到。"
            ctrl._codex_event("answer",(answer,time.perf_counter()))
            return answer
    ctrl.codex.close()
    ctrl.codex=Answer()
    dest=ROOT/"reports/handsfree.json"
    try:
        ctrl.warm()
        assert ready.wait(75), events
        report["dual_asr"]=ctrl.rec.mix is not None
        ctrl.converse()
        assert stream_started.wait(5)
        assert done.wait(70), events
        time.sleep(.25)
        assert report["opening_count"]==1 and queued.is_set() and played.is_set(),events
        assert len(report["sent"])==3 and all(c in text for c,text in zip(("代码","几点","机器"),report["sent"])), events
        session=ctrl._handsfree
        assert ctrl.job and session and not session.pending and session.accepting()
        ctrl.stop()
        assert session.released.wait(3)
        session.worker.thread.join(2)
        assert not session.worker.thread.is_alive() and ctrl._handsfree is None
        assert not ctrl.job and not any(k=="listen_fault" for _,k,_ in events)
        assert "sounddevice" not in sys.modules
        report.update(stopped=True, echo_skipped=True, portaudio=False, passed=True)
    finally:
        audio.sd.InputStream=original
        ctrl.close()
        dest.write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n",encoding="utf8")
        print(report["sent"], report.get("passed", False), "time", now(),flush=True)


if __name__=="__main__":
    main()
