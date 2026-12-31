"""WASAPI first, MME fallback. No microphone data is written to disk."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import queue
import threading
from time import perf_counter as monotonic

import numpy as np
import soxr

from .engines import RATE, detector
from .signal import DetectionLevel, has_dynamics
from .speech_text import closed_request, incomplete_opening, may_continue


class _SystemAudio:
    """Avoid even initializing PortAudio on startup, text turns or headless tests."""
    def __getattr__(self, name):
        import sounddevice
        return getattr(sounddevice, name)


sd = _SystemAudio()


def use_virtual_audio():
    """Process-local test backend. No import of PortAudio and no physical device access."""
    global sd
    from . import virtual_audio
    sd = virtual_audio


def _shared(device):
    if device.key.startswith("Windows WASAPI|"):
        return {"extra_settings": sd.WasapiSettings(exclusive=False, auto_convert=True)}
    return {}


@dataclass(frozen=True)
class Device:
    key: str
    name: str
    index: int
    rate: int
    channels: int
    default: bool


def _mapper(name):
    return any(s in name.casefold() for s in ("声音映射", "音效對應表", "sound mapper", "サウンド マッパー"))


def devices(kind: str):
    if getattr(sd, "VIRTUAL", False):
        return [Device("Virtual|"+kind, "Virtual "+kind, 0, sd.RATE, 2, True)]
    result = []
    infos = sd.query_devices()
    apis = sd.query_hostapis()
    for name in ("Windows WASAPI", "MME", "Windows DirectSound") if hasattr(sd, "WasapiSettings") else ():
        host = next((h for h in apis if h["name"] == name), None)
        if not host:
            continue
        for i in host["devices"]:
            info = infos[i]
            n = info["max_" + kind + "_channels"]
            if n and not _mapper(info["name"]) and not any(s in info["name"] for s in ("声音捕获驱动程序", "声音驱动程序")):
                result.append(Device(name + "|" + info["name"], info["name"], i,
                                     int(info["default_samplerate"]), min(2, n),
                                     i == host["default_" + kind + "_device"]))
    if not result:
        index = sd.default.device[0 if kind == "input" else 1]
        if index >= 0:
            d = infos[index]
            result.append(Device(d["name"], d["name"], index, int(d["default_samplerate"]),
                                 min(d["max_" + kind + "_channels"], 2), True))
    return result


def virtual_cable(inputs, outputs):
    """Return the matching stereo VB-CABLE pair, never the 16-channel endpoint."""
    def find(devices, prefix):
        options = [d for d in devices if d.key.startswith("Windows WASAPI|")
                   and d.name.casefold() == (prefix + " (VB-Audio Virtual Cable)").casefold()]
        return options[0] if len(options) == 1 else None
    return find(outputs, "CABLE Input"), find(inputs, "CABLE Output")


def candidates(kind, key):
    items = devices(kind)
    if key:
        matches = [d for d in items if d.key == key]
        if len(matches) != 1:
            raise RuntimeError(f"Selected {kind} device is unavailable. Choose another device.")
        return matches
    defaults = [d for d in items if d.default]
    if not defaults:
        raise RuntimeError(f"No default {kind} device")
    return defaults


def _output_candidates(key):
    """Only auto output may ask Windows to resolve its default route again."""
    try:
        defaults = candidates("output", key)
    except RuntimeError:
        if key:
            raise
        defaults = []
    yield from defaults
    if key or getattr(sd, "VIRTUAL", False):
        return
    # PortAudio caches endpoint IDs at startup. After a driver or jack change
    # they may be invalid even though Windows' own WAVE_MAPPER still works.
    # Never guess a different physical device or change the Windows default.
    infos = sd.query_devices()
    for host in sd.query_hostapis():
        if host["name"] != "MME":
            continue
        for i in host["devices"]:
            d = infos[i]
            n = d["max_output_channels"]
            if n and _mapper(d["name"]) and all(dev.index != i for dev in defaults):
                yield Device("MME|" + d["name"], d["name"], i,
                             int(d["default_samplerate"]), min(n, 2), True)
                return


def open_input(key, callback):
    """Start one stream. Only the system-default option can try other host APIs."""
    if key and key.startswith("app|"):
        if vars(sd).get("VIRTUAL", False):
            raise RuntimeError("Application capture is disabled in device-free tests.")
        from .process_audio import ProcessStream, Target, RATE as APP_RATE
        target = Target.parse(key)
        device = Device(key, target.exe, -1, APP_RATE, 2, False)
        return device, ProcessStream(device, callback).start()
    errors = []
    for device in candidates("input", key):
        stream = None
        try:
            # PortAudio can call back before start() returns. Bind the selected
            # rate and channel count before starting, including on a retry.
            def dispatch(x, n, times, status, dev=device):
                callback(dev, x, n, times, status)

            stream = sd.InputStream(device=device.index, samplerate=device.rate,
                                    channels=device.channels, callback=dispatch,
                                    dtype="float32", latency="low", blocksize=0, **_shared(device))
            stream.start()
            return device, stream
        except (sd.PortAudioError, ValueError) as exc:
            errors.append(f"{device.key.partition('|')[0]} ({exc})")
            if stream is not None:
                stream.close(ignore_errors=True)
    raise RuntimeError("无法打开麦克风，请检查 Windows 麦克风权限或在声音设置中切换设备。"
                       " / Check microphone access in Windows or select a different input. "
                       + " · ".join(errors))


def probe_input(duration=.28):
    """Exercise the production device selection without retaining microphone samples."""
    from time import sleep
    blocks = []
    dev, stream = open_input("", lambda device, x, n, times, status: blocks.append(n))
    try:
        sleep(duration)
        latency = stream.latency
    finally:
        stream.abort(ignore_errors=True)
        stream.close(ignore_errors=True)
    if not blocks:
        raise RuntimeError("没有收到麦克风数据。 / No microphone callbacks.")
    return dev, latency, blocks


@dataclass
class Capture:
    samples: np.ndarray
    end_time: float
    device_latency: float
    overflows: int = 0
    voice_bounds: tuple[int, int] | None = None

    def speech_only(self):
        if self.voice_bounds is None:
            return self.samples
        start, end = self.voice_bounds
        return self.samples[start:end]


def trailing_quiet(x):
    """Estimate the last audible frame independently from the VAD's internal hangover."""
    if not len(x):
        return 0.
    peak = float(np.max(np.abs(x)))
    signal = np.flatnonzero(np.abs(x) > max(.0001, .012 * peak))
    return (len(x) - 1 - int(signal[-1])) / RATE if signal.size else 0.


class Endpoint:
    """One utterance in automatic mode, or the entire press for hold-to-talk."""
    BEFORE = 4096  # 256 ms before the VAD boundary
    AFTER = 1536   # 96 ms already in the silence buffer

    def __init__(self, silence_ms, manual=False, on_candidate=None, needs_more=None, *,
                 on_voice=None, automatic=False):
        self.early = detector(128) if on_candidate and not manual and silence_ms > 128 else None
        # Keep the original VAD segment alive during a breath. Reopening a
        # completed segment loses the first 128 ms while VAD confirms speech.
        # A manually selected 288/544 ms must never take an automatic shortcut.
        self.automatic = automatic and not manual
        self.adaptive = self.automatic and self.early is not None and needs_more is None
        limit = 672 if silence_ms == 288 else 704
        self.vad = detector(limit if self.adaptive else silence_ms)
        self.on_candidate = on_candidate
        self.on_voice = on_voice
        self.needs_more = needs_more
        self.manual = manual
        self.buf = np.empty(0, dtype=np.float32)
        self.count = 0
        # A long wait for speech must not retain an unbounded microphone history.
        # Keep the pre-roll and a full 28 s turn even at the 3 s silence setting.
        self.blocks = deque(maxlen=1024)
        self.level = DetectionLevel()
        self.voice_bounds = None
        self.candidate = None
        self.short_pause = None
        self.pending = None
        self.silence_ms = silence_ms
        self.speech = False
        self.first = None
        self.last = None

    def _extract(self, start, end):
        # Only the detector gets the boosted signal. The extra consonant margins
        # come from audio we already have and do not extend the endpoint timer.
        audio = np.concatenate(self.blocks)
        base = self.count - len(audio)
        left = max(base, start - self.BEFORE)
        right = min(self.count, end + self.AFTER)
        return audio[left-base:right-base].copy(), left, right

    def _needs_time(self, audio):
        if not self.automatic or self.adaptive or self.candidate is None:
            return False
        proposed, future = self.candidate
        if future is None or not np.array_equal(audio, proposed):
            return False
        try:
            # Never block the capture loop on an unfinished local prediction.
            if not future.done():
                return False
            text = future.result().text
            return incomplete_opening(text) or bool(self.needs_more and self.needs_more(text))
        except Exception:
            return False

    def _result(self, start, end):
        self.short_pause = None
        audio, left, right = self._extract(start, end)
        if not has_dynamics(audio):
            self.first = self.pending = self.candidate = None
            self.speech = False
            return None
        self.voice_bounds = (max(0, start-left), min(len(audio), end-left))
        return audio, (self.count + len(self.buf) - right) / RATE

    def _confirmed_short_pause(self, frame):
        # Only automatic timing can adapt. The fixed presets, a waiting wake
        # word, F8 and a previous incomplete clause retain their full delay.
        if self.short_pause is None:
            return
        start, end, after = self.short_pause
        if (not self.vad.is_speech_detected() or self.early.is_speech_detected()
                or not self.vad.empty() or self.first is not None
                or float(np.max(np.abs(frame))) > .022):
            self.short_pause = None
            return
        if self.count < after or self.candidate is None:
            return
        # The early detector accounts for 128 ms. After the earliest endpoint
        # reserve 5 more frames in work mode or 2 in chat for a normal turn.
        normal = after + (5 if self.silence_ms == 544 else 2) * 512
        samples, future = self.candidate
        finish = normal
        try:
            if future is not None and future.done():
                speech = future.result()
                if (getattr(speech, "corroborated", False) and speech.language in ("zh", "en")
                        and closed_request(speech.text)):
                    finish = after
                elif (incomplete_opening(speech.text) or
                      (len(samples) <= 4.6 * RATE and may_continue(speech.text))):
                    # A short statement may be the first half of a sentence.
                    # The main detector will finish it or join the next phrase.
                    self.short_pause = None
                    return
        except Exception:
            pass  # A speculative failure must not lose a real utterance.
        if self.count < finish:
            return
        self.short_pause = None
        if np.array_equal(samples, self._extract(start, end)[0]):
            return self._result(start, end)

    def feed(self, samples):
        self.buf = np.concatenate((self.buf, samples))
        while len(self.buf) >= 512:
            frame = self.buf[:512]
            self.buf = self.buf[512:]
            self.blocks.append(frame.copy())
            detection = self.level.apply(frame)
            self.vad.accept_waveform(detection)
            self.count += 512
            self.speech |= self.vad.is_speech_detected()
            if self.pending is not None:
                start, end, until = self.pending
                if self.vad.is_speech_detected():
                    # Preserve the opening and join the next phrase to it.
                    self.pending = None
                    self.candidate = None
                elif self.count >= until:
                    result = self._result(start, end)
                    if result is not None:
                        return result
            if self.early:
                # An early pause starts recognition locally. Automatic timing
                # may shorten a later, uninterrupted and corroborated pause.
                self.early.accept_waveform(detection)
                if not self.early.empty():
                    self.short_pause = None
                    early = self.early.front
                    end = early.start + len(early.samples)
                    self.early.pop()
                    if self.vad.is_speech_detected():
                        start = self.first if self.first is not None else int(self.vad.current_segment.start)
                        if end - start >= 1600:
                            proposed, left, right = self._extract(start, end)
                            if has_dynamics(proposed):
                                self.candidate = (proposed, self.on_candidate(proposed))
                                if self.on_voice:
                                    # Use the exact same unpadded view as Capture.speech_only().
                                    self.on_voice(proposed[max(0, start-left):min(right, end)-left])
                                if self.adaptive and self.first is None and self.pending is None:
                                    hold = 8 if self.silence_ms == 544 else 3
                                    self.short_pause = start, end, self.count + hold * 512
                if self.short_pause is not None:
                    result = self._confirmed_short_pause(detection)
                    if result is not None:
                        return result
            if not self.vad.empty():
                segment = self.vad.front
                start = int(segment.start)
                end = start + len(segment.samples)
                self.vad.pop()
                if not self.manual:
                    if self.first is None and self.candidate is not None:
                        audio = self._extract(start, end)[0]
                        if self._needs_time(audio):
                            self.first = start
                            # Only extend automatic wake requests. A manually
                            # selected duration is independent of the transcript.
                            frames = max(3, min(12, (704-self.silence_ms)//32))
                            self.pending = (start, end, self.count + frames * 512)
                            continue
                    result = self._result(self.first if self.first is not None else start, end)
                    if result is not None:
                        return result
                    continue
                if self.first is None:
                    self.first = start
                self.last = end
            if not self.manual and self.first is not None and self.count-self.first >= 28 * RATE:
                result = self._result(self.first, self.count)
                if result is not None:
                    return result
            if self.manual and self.count >= 28 * RATE:
                return self.finish()
        return None

    def finish(self):
        if not self.manual or not self.speech:
            return None
        audio = np.concatenate([*self.blocks, self.buf])
        if self.last and not self.vad.is_speech_detected():
            end = min(len(audio), self.last + self.AFTER)
        else:
            end = len(audio)
        if not has_dynamics(audio[:end]):
            return None
        first = self.first
        if first is None and self.vad.is_speech_detected():
            first = int(self.vad.current_segment.start)
        self.voice_bounds = (first or 0, end if self.vad.is_speech_detected() else self.last or end)
        return audio[:end], (len(audio) - end) / RATE


class AppSilenceTimeout(TimeoutError):
    """The user-selected quiet period elapsed on a still-connected application."""


class AppWait:
    """Track audible output independently of VAD, stream heartbeats and playback pauses."""
    def __init__(self, seconds, now):
        self.seconds = seconds
        self.last = now
        self.quiet_since = now

    def check(self, now, audible=False, *, waiting=True, speech=False):
        if audible:
            self.quiet_since = now
        if audible or not waiting or speech:
            self.last = now
        elif self.seconds and now - self.last >= self.seconds:
            raise AppSilenceTimeout()


class Microphone:
    def __init__(self, device="", silence_ms=320, automatic=False):
        self.device = device
        self.silence_ms = silence_ms
        self.automatic = automatic
        self.cancelled = threading.Event()
        self.released = threading.Event()

    def capture(self, manual=False, level=None, on_open=None, on_candidate=None, on_utterance=None, needs_more=None,
                *, accepting=None, on_reset=None, on_voice=None, app_wait_seconds=0, waiting=None,
                idle_input=None):
        frames = queue.Queue(180)
        dropped = 0
        generation = accepting() if accepting else 1
        last_callback = monotonic()
        def callback(dev, x, count, times, status):
            nonlocal dropped, last_callback
            last_callback = monotonic()
            epoch = accepting() if accepting else 1
            if not epoch:
                return
            if status.input_overflow:
                dropped += 1
            # The input ADC timestamp is the first frame, not the end of the buffer.
            age = max(0., min(.3, times.currentTime - times.inputBufferAdcTime - count / dev.rate))
            try:
                frames.put_nowait((last_callback - age, epoch, x.copy()))
            except queue.Full:
                dropped += 1

        def new_endpoint():
            return Endpoint(self.silence_ms, manual, on_candidate, needs_more, on_voice=on_voice,
                            automatic=self.automatic)

        endpoint = new_endpoint()
        dev, stream = open_input(self.device, callback)
        try:
            app = self.device.startswith("app|")
            wait = AppWait(app_wait_seconds, monotonic()) if app and not manual else None
            next_idle = monotonic() + 5
            resample = soxr.ResampleStream(dev.rate, RATE, 1, dtype="float32", quality="LQ")
            if on_open:
                on_open(dev)
            last_stamp = monotonic()
            last_meter = 0
            while not self.cancelled.is_set():
                if wait and idle_input and monotonic() >= next_idle:
                    idle_input()
                    next_idle = monotonic() + 5
                if manual and self.released.is_set() and frames.empty():
                    # Preserve the last partial resampling block when the key is released.
                    delay = resample.delay() / RATE
                    tail = resample.resample_chunk(np.empty(0, dtype=np.float32), last=True)
                    result = endpoint.feed(tail) or endpoint.finish()
                    if result is None:
                        return None
                    end_time = last_stamp + delay - result[1] - trailing_quiet(result[0])
                    return Capture(result[0], end_time, stream.latency, dropped, endpoint.voice_bounds)
                try:
                    stamp, epoch, block = frames.get(timeout=.03)
                except queue.Empty:
                    # Process loopback may legitimately return no audio packets
                    # until playback starts. Keep device failures distinct from silence.
                    if not stream.active or (not app and monotonic() - last_callback > 3):
                        raise RuntimeError(getattr(stream, "error", "") or "Audio input stopped responding")
                    if wait:
                        wait.check(monotonic(), waiting=(not accepting or bool(accepting()))
                                   and (not waiting or waiting()))
                    continue
                if accepting and epoch != accepting():
                    continue
                if epoch != generation:
                    generation, dropped = epoch, 0
                    if wait:
                        wait = AppWait(app_wait_seconds, monotonic())
                    if on_reset:
                        on_reset()
                    endpoint = new_endpoint()
                    resample = soxr.ResampleStream(dev.rate, RATE, 1, dtype="float32", quality="LQ")
                mono = block.mean(axis=1) if dev.channels > 1 else block[:, 0]
                if wait:
                    # Use both channels, even when a stereo source cancels in mono.
                    audible = bool(np.max(np.abs(block)) > .0005)
                    wait.check(stamp, audible, waiting=not waiting or waiting(),
                               speech=endpoint.speech and stamp - wait.quiet_since < 1.5)
                    # Exact digital silence after the release tail needs no ASR or VAD.
                    # Keep the trailing zero padding already in the endpoint for the next onset.
                    if (not audible and stamp - wait.quiet_since > 1.5 and not endpoint.speech
                            and endpoint.pending is None and not np.any(block)):
                        if level and stamp - last_meter >= 1.:
                            level(0., False)
                            last_meter = stamp
                        continue
                if level and stamp - last_meter >= .045:
                    level(min(1., float(np.sqrt(np.mean(mono ** 2))) * 11), endpoint.speech)
                    last_meter = stamp
                x = resample.resample_chunk(mono)
                last_stamp = stamp - resample.delay() / RATE
                result = endpoint.feed(x)
                if result is not None:
                    end_time = last_stamp - result[1] - trailing_quiet(result[0])
                    cap = Capture(result[0], end_time, stream.latency, dropped, endpoint.voice_bounds)
                    if accepting and epoch != accepting():
                        continue
                    if not manual and on_utterance is not None and not on_utterance(cap):
                        # While matching a name the audio callback keeps queuing the next words.
                        # Never close/reopen the device in the middle of a two-part address.
                        endpoint = new_endpoint()
                        dropped = 0
                        del cap, result
                        continue
                    return cap
        finally:
            stream.abort(ignore_errors=True)
            stream.close(ignore_errors=True)


class Player:
    """A short callback queue, with first audible sample time from the device clock."""
    def __init__(self, device="", gain=1.0, silent_test=False):
        self.device, self.gain = device, gain
        self.silent_test = silent_test
        self.stream = None
        self.current = None
        self.last_latency = 0.
        self.last_mapped = False
        self.buffer = deque()
        self._lock = threading.Lock()
        self._until = 0.
        self.first = None
        self.underruns = 0
        self._empty_frames = 0
        self.max_gap_ms = 0.
        self._event = threading.Event()
        self._event.set()

    def open(self):
        if self.stream and self.stream.active:
            return
        self.close()
        errors = []
        for dev in _output_candidates(self.device):
            try:
                self.current = dev
                self.stream = sd.OutputStream(
                    device=dev.index, samplerate=dev.rate, channels=dev.channels, dtype="float32",
                    blocksize=0, latency="low", callback=self._callback, **_shared(dev))
                self.stream.start()
                self.last_latency = float(getattr(self.stream, "latency", 0.))
                self.last_mapped = self.mapped
                return
            except (sd.PortAudioError, ValueError) as exc:
                errors.append(f"{dev.key.partition('|')[0]} ({exc})")
                self.close()
        raise RuntimeError("无法打开播放设备，请检查耳机连接或在声音设置中切换设备。"
                           " / Check your headphones or choose another output. " + " · ".join(errors))

    @property
    def mapped(self):
        return bool(self.stream and self.current and _mapper(self.current.name))

    def _callback(self, out, frames, times, status):
        out.fill(0.)
        offset = 0
        with self._lock:
            if status.output_underflow and self.buffer:
                self.underruns += 1
            while self.buffer and offset < frames:
                x, pos, mark = self.buffer[0]
                if not pos and not mark and self._empty_frames:
                    self.max_gap_ms = max(self.max_gap_ms, 1000 * self._empty_frames / self.current.rate)
                    self._empty_frames = 0
                take = min(frames - offset, len(x) - pos)
                seg = x[pos:pos+take]
                if not self.silent_test:
                    out[offset:offset+take, :] = seg[:, None]
                lag = max(0., min(.5, times.outputBufferDacTime - times.currentTime))
                dac = monotonic() + lag
                if mark and self.first is None:
                    loud = np.flatnonzero(np.abs(seg) >= .002)
                    if loud.size:
                        self.first = dac + (offset + int(loud[0])) / self.current.rate
                offset += take
                self._until = dac + offset / self.current.rate
                if pos + take == len(x):
                    self.buffer.popleft()
                else:
                    self.buffer[0] = (x, pos+take, mark)
            if self._until and not self.buffer:
                # Count only silence inserted by our queue, excluding the voice's own pauses.
                # It is a gap only if another chunk of the same reply subsequently starts.
                self._empty_frames += frames - offset
            if not self.buffer and monotonic() >= self._until:
                self._event.set()

    def enqueue(self, x, rate, first=False):
        self.open()
        x = np.ascontiguousarray(x, dtype="float32")
        if rate != self.current.rate:
            x = soxr.resample(x, rate, self.current.rate, quality="HQ")
        x = np.clip(x * self.gain, -.99, .99).astype(np.float32, copy=False)
        with self._lock:
            if first:
                self.first = None
                self.underruns = 0
                self.max_gap_ms = 0.
                self._empty_frames = 0
            self._event.clear()
            self.buffer.append((x, 0, first))

    def stop(self):
        with self._lock:
            self.buffer.clear()
            self._until = 0.
            self._empty_frames = 0
            self._event.set()

    @property
    def drained(self):
        return self._event.is_set()

    def wait(self, timeout=120.):
        deadline = monotonic() + timeout
        while not self._event.wait(.06):
            if monotonic() > deadline or not self.stream or not self.stream.active:
                self.stop()
                raise RuntimeError("Audio device stopped responding")

    def close(self):
        self.stop()
        stream, self.stream = self.stream, None
        if stream is not None:
            try:
                stream.abort(ignore_errors=True)
            finally:
                stream.close(ignore_errors=True)
