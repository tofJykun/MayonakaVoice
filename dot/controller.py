"""Coordinate voice, local playback and Codex without blocking the Qt event loop."""
from __future__ import annotations

import copy
from concurrent.futures import ThreadPoolExecutor
import sys
from dataclasses import dataclass, field
from queue import Empty, Queue
import threading
from time import perf_counter as clock
from typing import Callable

from .codex import Codex, SessionBusy, session_label
from .settings import ROOT, TTS_HOME, Settings
from .paths import WORKSPACE
from . import library
from .wake import WakeGate
from .speech_text import word_costs, correct, spoken_language, clean, transcription_options
from .delivery import complete_opening, early_phrase, phrases, spoken_reply, style_tag, read_guide


class Worker:
    def __init__(self, name, failure, idle=None):
        self._jobs = Queue()
        self.failure = failure
        self._idle = idle
        self.thread = threading.Thread(target=self._loop, name=name, daemon=True)
        self.thread.start()

    def post(self, func, *args):
        self._jobs.put((func, args))

    def _loop(self):
        # PortAudio can be imported on the Qt thread or the audio thread. WASAPI
        # still needs a COM apartment on the thread that starts its streams.
        uninitialize = None
        if sys.platform == "win32" and threading.current_thread().name in ("dot-speech", "dot-microphone"):
            import ctypes
            ole = ctypes.windll.ole32
            if ole.CoInitializeEx(None, 0) >= 0:
                uninitialize = ole.CoUninitialize
        try:
            while True:
                try:
                    func, args = self._jobs.get(timeout=20 if self._idle else None)
                except Empty:
                    func, args = self._idle, ()
                if not func:
                    break
                try:
                    func(*args)
                except Exception as exc:
                    self.failure(exc)
                finally:
                    # Do not keep the previous recording, task or reply alive
                    # while the worker waits for another user interaction.
                    del func, args
        finally:
            if uninitialize:
                uninitialize()

    def finish(self):
        self.post(None)


@dataclass
class Interaction:
    settings: Settings
    kind: str
    stop: threading.Event = field(default_factory=threading.Event)
    release: threading.Event = field(default_factory=threading.Event)
    audio_done: threading.Event = field(default_factory=threading.Event)
    mic: object = None
    reply_started: bool = False
    last_sound: float | None = None
    asr_ms: int = 0
    sent: float | None = None
    received: float | None = None
    error: str = ""
    prediction: tuple | None = None
    voice_check: tuple | None = field(default=None, repr=False)
    language: str = ""
    serial: int = 0
    gate: WakeGate | None = None
    screened: tuple[str, str] | None = None
    review_alternate: str = field(default="", repr=False)
    lead: str = ""
    opening_requested: bool = False
    opening_audio: tuple | None = field(default=None, repr=False)
    system_speech: bool = False
    final_text: str = ""
    final_ready: threading.Event = field(default_factory=threading.Event)
    conversation: object | None = None
    accepted: float | None = None
    dispatched: float | None = None


class Controller:
    def __init__(self, settings: Settings, callback: Callable, *, silent_test=False):
        self.settings = settings
        self._emit = callback
        self.closing = False
        self.silent = silent_test
        self.player = self.synth = self.rec = None
        self.speaker = None
        self.codex = Codex(WORKSPACE, self._codex_event)
        self.network = Worker("dot-codex", self._network_error)
        self._last_language = ""
        self._deferred = ""
        self._retrying_audio = False
        self.audio = Worker("dot-speech", self._audio_error, self._idle_audio)
        self.predictor = ThreadPoolExecutor(1, thread_name_prefix="dot-pause")
        self.job = None
        self.serial = 0
        self._current_voice = ""
        self._languages_primed = False
        self._preload_deferred = False
        self._app_readers_cold = False
        self.gpu = False
        self._list_epoch = 0
        self._handsfree = None

    def send_event(self, name, value=None):
        if not self.closing:
            self._emit(name, value)

    def start(self):
        self.network.post(self._startup)
        self.warm()

    def _startup(self):
        try:
            if not self.codex.signed_in():
                self.send_event("login_needed")
                return
            self._refresh("", None, self._list_epoch)
            if self.settings.last_thread:
                self._select(self.settings.last_thread)
            self.send_event("models", self.codex.model_choices())
        finally:
            self.send_event("initialized")

    def reconnect(self, workspace):
        def connect():
            self.codex.close()
            self.codex = Codex(workspace, self._codex_event)
            self._startup()
        self.network.post(connect)

    def warm(self):
        self.send_event("warming", self.settings.voice)
        self.audio.post(self._warm, copy.deepcopy(self.settings))

    def change_memory_policy(self, enabled):
        # Serialize the switch with model construction and playback. Do not
        # apply unsaved settings just because the user previews a voice.
        self.audio.post(self._change_memory_policy, enabled)

    def _change_memory_policy(self, enabled):
        from .runtime import set_adaptive_memory
        set_adaptive_memory(enabled)
        self._languages_primed = False
        self._preload_deferred = False
        self._current_voice = ""
        if enabled:
            self._release_idle_voices(self.settings.voice, self._last_language)

    def refresh_library(self, bank_changed):
        self.audio.post(self._refresh_library, bank_changed)

    def _refresh_library(self, bank_changed):
        if self.synth is not None:
            self.synth.refresh_voices(bank_changed)
        self._current_voice = ""

    def _warm(self, cfg):
        if self.closing:
            return
        from .runtime import SpeechMemoryLow, adaptive_memory_enabled, allocation_failure
        self._deferred = ""
        try:
            self._load_speech(cfg)
        except (MemoryError, OSError, RuntimeError) as exc:
            if not isinstance(exc, SpeechMemoryLow) and not (adaptive_memory_enabled() and allocation_failure(exc)):
                raise
            # The rest of the system may already be near its commit limit at
            # launch. Keep Codex text working. The idle worker retries later.
            self._deferred = "all"
            self.send_event("audio_postponed")

    def _load_speech(self, cfg):
        from .runtime import allows_memory, memory_limited, require_memory, reserving_gpu, SpeechMemoryLow
        if self.rec is None:
            # A single recognizer can still capture and transcribe while a
            # second recognizer or the selected local voice must wait.
            require_memory(320, active=True)
        from .engines import CUDA, Recognizer, Synthesizer, detector
        from .audio import Player
        self.gpu = CUDA if self.synth is None else self.synth.using_gpu
        if self.rec is None:
            rec = Recognizer()
            try:
                rec.warm()
                detector(cfg.endpoint_ms)
                word_costs()
            except Exception:
                rec.close()
                raise
            self.rec = rec
        elif getattr(self.rec, "mix_pending", False):
            self.rec.ensure_bilingual()
        if self.closing:
            return
        if self.synth is None:
            self.synth = Synthesizer()
        changed_mode = getattr(self.synth, "casual", False) != cfg.casual
        self.synth.casual = cfg.casual
        if cfg.speaker_filter and not self.speaker:
            from .speaker import Speaker
            require_memory(160)
            self.speaker = Speaker()
        elif not cfg.speaker_filter:
            self.speaker = None
        if self.player is None or self.player.device != cfg.output:
            if self.player:
                self.player.close()
            self.player = Player(cfg.output, cfg.volume / 100., self.silent)
        self.player.gain = cfg.volume / 100.
        # Keep models warm, never a silent sound-card session. No stream is
        # opened by startup, changing a voice, or turning automatic speech on.
        self.player.close()
        if self._app_readers_cold:
            self._current_voice = ""
            self._app_readers_cold = False
        if not cfg.auto_speak:
            self._discard_readers()
        elif cfg.voice.startswith(("google:", "volc:")):
            self._discard_readers()
            self._current_voice = cfg.voice
        elif self._trim_app_readers(cfg, warming=True):
            # Keep app transcription usable. Sending an edited request or
            # previewing a voice can still load its reader on demand.
            self._current_voice = cfg.voice
        elif cfg.voice != self._current_voice or changed_mode:
            family = cfg.voice.partition(":")[0]
            light = cfg.casual and family in ("rvc", "sovits")
            old_family = self._current_voice.partition(":")[0]
            # Changing just a speaker or replacing an RVC decoder reuses the
            # base model. Avoid unloading and rebuilding all other languages.
            if (family in ("gsv", "bvp") or reserving_gpu()
                    or not allows_memory(commit=1536 if family == old_family else 3500)):
                # Foreground work in other applications takes priority over
                # keeping optional or previously selected voice engines resident.
                base = "plus" if light else self._base_engine(cfg.voice)
                for engine in tuple(self.synth.engines):
                    if engine != base:
                        self.synth.engines.pop(engine)
                        self._languages_primed = False
            if cfg.voice.partition(":")[0] not in library.CONVERTERS and self.synth.converter:
                self.synth.converter.close()
                self.synth.converter = None
            lang = library.preview_language(cfg.voice, TTS_HOME, cfg.cross_language)
            sample = library.CUES[lang].split("。")[0].split(".")[0]
            try:
                self.synth.speak(sample, cfg.voice, cfg.speed, lang=lang)
            except SpeechMemoryLow:
                # A text-only or transcription-only turn is still useful.
                self._discard_readers()
                self._deferred = "output"
                self.send_event("warm", {"cuda": self.gpu, "voice": cfg.voice})
                self.send_event("speech_deferred")
                return
            if self.closing:
                return
            second = "zh" if lang != "zh" else "en"
            # A mixed Mandarin sentence needs both readers. Warm the bilingual
            # engine before optional dialects so it never loads between clauses.
            bilingual = not light or "kokoro" in self.synth.engines or allows_memory(commit=3584)
            # A translated v2Pro pass would evict the Mandarin model. BertVITS
            # already has the same graphs loaded for all four native languages.
            if family not in ("gsv", "bvp") and bilingual and (
                    library.native(cfg.voice, second) or cfg.cross_language or light):
                try:
                    self.synth.speak("语音已就绪。" if second == "zh" else "Ready to talk.", cfg.voice, cfg.speed,
                                     lang=second)
                except SpeechMemoryLow:
                    pass  # Keep primary speech available and defer optional language loading.
            self._current_voice = cfg.voice
        if not self._app_readers_cold:
            self._preload_languages(cfg)
        if self.closing:
            return
        self._check_provider()
        self.send_event("warm", {"cuda": self.gpu, "voice": cfg.voice})
        if memory_limited() and not getattr(self, "_memory_notice", False):
            self._memory_notice = True
            self.send_event("memory_limited")

    def _preload_languages(self, cfg):
        """Retry only work that memory pressure deferred, never missing plugins."""
        from .runtime import can_preload, reserving_gpu
        self._preload_deferred = False
        if (not cfg.auto_speak or self._languages_primed or reserving_gpu()
                or cfg.voice.startswith(("google:", "volc:", "gsv:", "bvp:"))):
            return
        if can_preload():
            self._warm_languages()
        else:
            self._preload_deferred = True

    def _warm_languages(self):
        from .engines import SUPER, YUE
        from .runtime import allows_memory, optional_reader_fits, SpeechMemoryLow
        from .languages import LAURA, PLUS
        if self.settings.cross_language:
            # Prepare the native readers without loading an unrelated conversion model.
            for folder, key, text, budget in ((PLUS, "plus", "こんにちは。", 2304),
                                               (LAURA, "laura", "안녕하세요.", 2304),
                                               (YUE, "yue", "今日天氣幾好呀。", 2688)):
                if self.closing:
                    return
                if key in self.synth.engines or not folder.is_dir():
                    continue
                if not optional_reader_fits(key) or not allows_memory(physical=1024, commit=budget):
                    self._preload_deferred = True
                    continue
                try:
                    if key == "yue":
                        self.synth.speak(text, "yue:0", lang=key)
                    else:
                        self.synth.engine(key).generate(text, 1.08)
                except SpeechMemoryLow:
                    self._preload_deferred = True
                except Exception:
                    continue
            self._languages_primed = all(key in self.synth.engines for key in ("plus", "laura", "yue"))
            return
        # A Japanese pass warms the shared Korean vocoder as well as the
        # Japanese dictionary. Measured increases were 356 and 333 MiB.
        # Check the remaining budget again before each optional engine.
        for path, key, text, lang, budget in (
                (SUPER, "supertonic:4", "こんにちは。", "ja", 2560),
                (YUE, "yue:0", "今日天氣幾好呀。", "yue", 2688)):
            if self.closing:
                return
            if key.partition(":")[0] in self.synth.engines or not path.is_dir():
                continue
            if not optional_reader_fits(key.partition(":")[0]) or not allows_memory(physical=1024, commit=budget):
                self._preload_deferred = True
                continue
            try:
                self.synth.speak(text, key, lang=lang)
            except SpeechMemoryLow:
                self._preload_deferred = True
            except Exception:
                pass  # A missing optional language must not disable the selected voice.
        self._languages_primed = all(key in self.synth.engines for key in ("supertonic", "yue"))

    def _check_provider(self):
        if self.gpu and self.synth.force_cpu:
            self.gpu = False
            self._languages_primed = False
            self.send_event("cpu_fallback")

    @staticmethod
    def _base_engine(voice):
        family = voice.partition(":")[0]
        if family in ("gsv", "bvp"):
            # These graphs live in synth.converter. No external base reader
            # is needed for a native sentence.
            return None
        if family in library.CONVERTERS:
            return "kokoro"
        if family == "fanchen":
            return "fanchen:0"
        return voice if family in (*library.EXTRA, "niao") else family

    def _discard_readers(self):
        if self.synth is not None:
            self.synth.refresh_voices()
            self.synth.engines.clear()
        self._current_voice = ""
        self._languages_primed = False
        self._preload_deferred = False

    def _trim_app_readers(self, cfg, *, warming=False):
        """Leave memory for the browser during app capture. Speech worker only."""
        from .runtime import allows_memory
        if (not self.synth or not cfg.auto_speak or not cfg.mic.startswith("app|")
                or cfg.voice.startswith(("google:", "volc:"))):
            return False
        # Reviewed app audio can lead to many consecutive turns. Keep the
        # selected voice warm. Only reclaim it under real pressure, with a
        # higher threshold for rebuilding it to avoid repeated reloads.
        has_reader = bool(self.synth.engines or self.synth.converter)
        cold = warming and not has_reader
        if allows_memory(commit=2100 if cold else 896, physical=560 if cold else 256):
            return False
        if has_reader:
            self._discard_readers()
        self._current_voice = cfg.voice
        self._preload_deferred = False
        self._app_readers_cold = True
        return True

    def _idle_audio(self):
        # Runs on the owning speech worker. Never unload a playing or queued
        # turn's reader. Muted users retain ASR and can still preview on demand.
        job = self.job
        live = getattr(job, "conversation", None)
        if self.closing or (job and (not live or live.busy or live.cancel.is_set())):
            return
        from .runtime import allows_memory
        if self._deferred:
            low = self._deferred == "all"
            cost = 1320 if low else (2944 if self.settings.voice.startswith(
                ("rvc:", "sovits:")) else 2272)
            if allows_memory(commit=cost, physical=400 if low else 640):
                self._retrying_audio = True
                try:
                    self._warm(copy.deepcopy(self.settings))
                finally:
                    self._retrying_audio = False
                if not self._deferred and not self._app_readers_cold:
                    self.send_event("audio_ready_again")
            return
        if not live and getattr(self.rec, "mix_pending", False) and allows_memory(commit=3200, physical=960):
            self.rec.ensure_bilingual()
        if not self.synth:
            return
        if not self.settings.auto_speak:
            if self.synth.engines or self.synth.converter:
                self._discard_readers()
            return
        if self._trim_app_readers(self.settings):
            return
        if (self._app_readers_cold and not live and not self.synth.engines and not self.synth.converter
                and allows_memory(commit=2272, physical=640)):
            self._current_voice = ""
            self._warm(copy.deepcopy(self.settings))
            return
        self._release_idle_voices(self.settings.voice, self._last_language)
        if not live and self._preload_deferred and self._current_voice == self.settings.voice:
            self._preload_languages(self.settings)
            self._check_provider()

    def _release_idle_voices(self, voice, language=""):
        """Release optional warm models if another application needs memory."""
        from .runtime import adaptive_memory_enabled, allows_memory, private_mib, reserving_gpu
        heavy = adaptive_memory_enabled() and private_mib() > 1220
        if self.synth is None or (not heavy and not reserving_gpu() and allows_memory(commit=2816, physical=768)):
            return
        keep = {self._base_engine(voice)}
        if voice.startswith("gsv:") and language == "en":
            keep.add("kokoro")
        if getattr(self.synth, "casual", False) and voice.startswith(("rvc:", "sovits:")):
            keep.add("plus")
            if language == "zh" and not allows_memory(commit=1152):
                keep.discard("kokoro")
        if language in ("ja", "ko") and not library.native(voice, language):
            keep.add("supertonic")
            keep.add("plus" if language == "ja" else "laura")
        if language == "yue":
            keep.add("yue")
        for key in tuple(self.synth.engines):
            if key not in keep:
                self.synth.engines.pop(key)
                self._languages_primed = False
                if not reserving_gpu() and key in ("plus", "laura", "supertonic", "yue"):
                    self._preload_deferred = True
                if not heavy and not reserving_gpu() and allows_memory(commit=2432, physical=768):
                    break

    def refresh(self, query="", cursor=None):
        self._list_epoch += 1
        self.network.post(self._refresh, query, cursor, self._list_epoch)

    def _refresh(self, query, cursor, epoch):
        if epoch != self._list_epoch:
            return
        data, page = self.codex.list(query, cursor)
        if epoch == self._list_epoch:
            self.send_event("sessions", (data, page, bool(cursor), query))

    def select(self, thread_id):
        self.network.post(self._select, thread_id)

    def _select(self, thread_id):
        try:
            data = self.codex.select(thread_id)
        except SessionBusy:
            self.send_event("session_busy", (thread_id, self.codex.attached))
            return
        if data:
            try:
                history = self.codex.history(5)
            except Exception:
                history = []
            self.send_event("selected", (data["id"], session_label(data), history, data.get("cwd", "")))
        else:
            self.send_event("selected", ("", "", [], str(WORKSPACE)))

    def _network_error(self, exc):
        if self.closing:
            return
        self.send_event("network_error", str(exc)[:1200])

    @staticmethod
    def _speech_error(exc):
        if isinstance(exc, MemoryError):
            return ("Windows 无法分配内存。请释放内存，或在声音设置中开启“根据内存调整软件功能”。"
                    " / Windows could not allocate memory. Free memory or turn on "
                    "“Adjust speech features to available memory” under Audio.")
        return str(exc)

    def _audio_error(self, exc):
        if self.closing:
            return
        self.send_event("audio_error", self._speech_error(exc)[:1200])

    def _new_job(self, kind):
        if self.job:
            return None
        self.serial += 1
        job = Interaction(copy.deepcopy(self.settings), kind, serial=self.serial)
        # A manual per-chat opt-in also plays that chat's explicit cues.
        # Plain replies still follow the separate, globally local setting.
        sid = getattr(getattr(self,"codex",None),"selected",None)
        if sid and sid == self.codex.attached and kind != "guide":
            from .reading_guide import marker
            job.settings._chat_cues = bool(job.settings.session_rules.get(marker(sid),0) & 2)
        if not job.settings.proactive and kind in ("listen", "hold"):
            cfg = job.settings
            job.gate = WakeGate.from_settings(cfg)
        self.job = job
        return job

    def _complete(self, job, result):
        job.opening_audio = None
        if job.conversation:
            job.conversation.finished(job, result)
            return
        self._finish_once(job, result)

    def _finish_once(self, job, result):
        if job is self.job:
            self.job = None
            self.send_event("done", (result, job.kind, job.error, job.serial))

    def converse(self):
        """Start a user-initiated, session-bound conversation. Never open audio on launch."""
        if self.settings.review_input or not self.settings.continuous or not self.settings.listen_ahead:
            self.listen()
            return
        from .handsfree import Conversation
        job = self._new_job("listen")
        if not job:
            return
        self._handsfree = job.conversation = Conversation(self, job)
        self.send_event("phase", "opening")
        self._handsfree.start()

    def listen(self, manual=False):
        job = self._new_job("hold" if manual else "listen")
        if not job:
            return
        self.send_event("phase", "opening")
        self.audio.post(self._capture, job)

    def release(self):
        job = self.job
        if job and job.kind == "hold":
            job.release.set()

    def _capture(self, job):
        from .audio import AppSilenceTimeout, Microphone
        try:
            cfg = job.settings
            mic = Microphone(cfg.mic, cfg.endpoint_ms, cfg.silence_ms == 0)
            mic.cancelled, mic.released = job.stop, job.release
            job.mic = mic
            if job.stop.is_set():
                self._complete(job, "cancel")
                return
            options = {}
            if cfg.speaker_filter:
                options["on_voice"] = lambda x: self._predict_voice(job, x)
            if job.kind == "listen":
                if cfg.mic.startswith("app|"):
                    self._trim_app_readers(cfg)
                    options.update(app_wait_seconds=cfg.app_wait_seconds, idle_input=lambda: self._trim_app_readers(cfg))
                if job.gate or cfg.mic.startswith("app|"):
                    # A music/noise segment with no words must not end app review.
                    options["on_utterance"] = lambda cap: self._screen_live(job, cap)
                if job.gate:
                    options["needs_more"] = job.gate.keep_listening
            cap = mic.capture(manual=job.kind == "hold", **options,
                              on_candidate=lambda x: self._predict(job, x),
                              level=lambda value, talking: self.send_event("level", (value, talking)),
                              on_open=lambda dev: self.send_event("phase", "hold" if job.kind=="hold" else "listening"))
            job.mic = None
            if job.stop.is_set() or cap is None:
                self._complete(job, "cancel" if job.stop.is_set() else "empty")
                return
            if cap.overflows:
                self.send_event("dropped", cap.overflows)
            self._transcribe(job, cap)
        except AppSilenceTimeout:
            self._complete(job, "cancel" if job.stop.is_set() else "app_timeout")
        except Exception as exc:
            job.error = str(exc)
            self._complete(job, "error")
        finally:
            job.mic = None

    def _predict(self, job, samples):
        if self.closing or job.stop.is_set():
            return
        if job.prediction:
            job.prediction[1].cancel()
        job.prediction = samples, self.predictor.submit(self.rec.decode, samples)
        return job.prediction[1]

    def _predict_voice(self, job, samples):
        """Use the remaining pause after local ASR, without a second inference pool."""
        cfg, speaker = job.settings, self.speaker
        if (self.closing or job.stop.is_set() or not cfg.speaker_filter
                or not cfg.speaker_profile or not speaker):
            return
        if job.voice_check:
            job.voice_check[-1].cancel()
        args = (cfg.speaker_profile, cfg.speaker_threshold)
        check = self.predictor.submit(speaker.matches, samples, *args)
        job.voice_check = samples, speaker, args, check

    def _matches_voice(self, job, samples):
        import numpy as np
        cfg, speaker = job.settings, self.speaker
        args = (cfg.speaker_profile, cfg.speaker_threshold)
        previous, job.voice_check = job.voice_check, None
        if previous:
            candidate, owner, original, check = previous
            if owner is speaker and original == args and np.array_equal(candidate, samples):
                return check.result()
            check.cancel()
        # A changed boundary or setting requires a fresh comparison. The shared
        # single worker serializes it with any unfinished earlier comparison.
        return self.predictor.submit(speaker.matches, samples, *args).result()

    def _decode(self, job, samples):
        if job.prediction:
            import numpy as np
            candidate, future = job.prediction
            job.prediction = None
            if np.array_equal(candidate, samples):
                try:
                    return future.result()
                except Exception:
                    pass
            else:
                future.cancel()
        # A pause can be mid-sentence. Always recognize the entire confirmed turn.
        return self.predictor.submit(self.rec.decode, samples).result()

    def _screen_live(self, job, cap):
        """Filter in the input worker. Never emit ambient speech to the GUI or transport."""
        status, text = self._recognize(job, cap)
        if status in ("ignore", "armed", "dismiss", "filtered", "empty"):
            job.prediction = None
            if status == "armed":
                self.send_event("armed", job.settings.wake_seconds)
            elif status == "dismiss":
                self.send_event("armed", 0)
            return job.stop.is_set()
        job.screened = status, text
        return True

    def _recognize(self, job, cap):
        job.review_alternate = ""
        job.last_sound = cap.end_time
        start = clock()
        if job.settings.speaker_filter:
            if not job.settings.speaker_profile or not self.speaker:
                return "profile_error", ""
            try:
                matched = self._matches_voice(job, cap.speech_only())
            except Exception:
                return "profile_error", ""
            if job.stop.is_set():
                return "cancel", ""
            if not matched:
                return "filtered", ""
        speech = self._decode(job, cap.samples)
        job.asr_ms = round((clock() - start)*1000)
        job.language = speech.language
        text = speech.text.strip()
        if not text:
            return "empty", ""
        if job.gate:
            duration = len(cap.speech_only()) / 16000.
            match = job.gate.check(text, cap.end_time-duration, cap.end_time, getattr(speech, "alternate", ""))
            if match.state != "send":
                return "dismiss" if match.state == "cancel" else match.state, ""
            text = match.text
        else:
            # Only an accepted, ungated utterance may expose a second reading.
            # Never put the wake name or a rejected room transcript into the editor.
            text, other = transcription_options(text, getattr(speech,"alternate",""), job.language)
            if other and (job.settings.review_input or cap.overflows):
                job.review_alternate = correct(other, job.settings.glossary)
        # Input corrections must never manufacture a wake word.
        text = correct(text, job.settings.glossary)
        return ("send", text) if text else ("empty", "")

    def _transcribe(self, job, cap):
        self.send_event("phase", "recognizing")
        status, text = job.screened or self._recognize(job, cap)
        job.screened = None
        if job.stop.is_set():
            self._complete(job, "cancel")
        elif status != "send":
            self._complete(job, status)
        elif job.settings.review_input or cap.overflows:
            options = (text, job.language)
            if job.review_alternate and job.review_alternate != text:
                options += (job.review_alternate,)
            self.send_event("review", options)
            self._complete(job, "review")
        else:
            self._dispatch_voice(job, text)

    def _dispatch_voice(self, job, text):
        self.send_event("user", (text, job.language))
        self.send_event("phase", "thinking")
        self.audio.post(self._prime_player, job)
        self.network.post(self._ask, job, text)

    def send_text(self, text):
        if not text.strip():
            return
        job = self._new_job("typed")
        if job:
            job.language = spoken_language(text)
            self.send_event("user", (text, ""))
            self.send_event("phase", "thinking")
            self.audio.post(self._prime_player, job)
            self.network.post(self._ask, job, text)

    def can_send_guide(self, sid):
        return bool(sid and not self.job and not self.closing and not self.codex.active
                    and self.codex.selected == sid == self.codex.attached)

    def send_rule(self, sid, bit, enabled):
        """Only explicit UI changes. Bind the state and request to one attached thread."""
        from .reading_guide import marker, request
        if not self.can_send_guide(sid) or bit not in (1,2,4):
            return False
        old = self.settings.session_rules.get(marker(sid), 0)
        new = old | bit if enabled else old & ~bit
        if new == old:
            return False
        text = request(old, new, self.settings.en)
        job = self._new_job("guide")
        if not job:
            return False
        job.settings.casual = job.settings.auto_speak = job.settings.fast_tier = False
        self.send_event("phase", "thinking")
        self.network.post(self._ask, job, text, sid, new)
        return True

    def set_auto_speak(self, enabled):
        self.settings.auto_speak = enabled
        if not enabled and self._deferred == "output":
            self._deferred = ""
        self.audio.post(self._sync_output)

    def _sync_output(self):
        if not self.player or self.closing:
            return
        if not self.settings.auto_speak:
            self.player.close()
            self._discard_readers()

    def _prime_player(self, job):
        if self.player and job.settings.auto_speak and not job.stop.is_set():
            try:
                if job.settings.voice.startswith(("google:", "volc:")):
                    return
                self._release_idle_voices(job.settings.voice, job.language)
                if library.native(job.settings.voice, job.language):
                    if ((self._app_readers_cold or self._deferred == "output")
                            and not job.final_ready.is_set() and not job.reply_started and not self.closing):
                        # Do not block capture or a completed reply with a warm-up
                        # utterance. Prepare the same reader the real reply uses.
                        self.synth.prepare_reader(job.settings.voice, job.language)
                    return
                if job.language in ("ja","ko") and job.settings.cross_language:
                    engine = "plus" if job.language == "ja" else "laura"
                    if engine not in self.synth.engines:
                        self.synth.engine(engine).generate("こんにちは。" if job.language == "ja" else "안녕하세요.", 1.08)
                elif job.language in ("ja","ko") and "supertonic" not in self.synth.engines:
                    text = "こんにちは。" if job.language == "ja" else "안녕하세요."
                    self.synth.speak(text, "supertonic:0", lang=job.language)
                if job.language=="yue" and "yue" not in self.synth.engines:
                    self.synth.speak("你好。", "yue:0")
            except Exception:
                pass  # Optional preloading must never interrupt the text turn.

    def _ask(self, job, text, required_thread=None, rule_mask=None):
        try:
            if job.stop.is_set():
                self._complete(job, "cancel")
                return
            self.codex.casual_model = job.settings.casual_model
            options = {}
            if required_thread is not None:
                options.update(required_thread=required_thread, accepted=lambda: self.send_event(
                    "rules_sent", (required_thread, rule_mask)))
            def sent(stamp):
                job.sent = stamp
                if job.kind == "guide":
                    self.send_event("user", (text, ""))
            answer = self.codex.turn(text, request_handler=self._human_request, cancelled=job.stop,
                                     ready=sent, casual=job.settings.casual,
                                     fast_tier=job.settings.fast_tier, **options)
            job.final_ready.set()
            if job.reply_started:
                job.audio_done.wait()
            if job.stop.is_set():
                self._complete(job, "cancel")
            elif job.error:
                self._complete(job, "error")
            elif not answer:
                self._complete(job, "no_answer")
            else:
                self._complete(job, "ok")
        except Exception as exc:
            if isinstance(exc, SessionBusy):
                self.send_event("session_busy", (exc.thread_id, self.codex.attached))
            job.error = str(exc)
            job.final_ready.set()
            if job.reply_started:
                job.audio_done.wait()
            # Only offer a safe retry when turn/start was never attempted. A timed
            # out start may have reached Codex even if its response was lost.
            self._complete(job, "unsent" if job.sent is None and not job.stop.is_set() else "error")

    def _human_request(self, method, params):
        if not self.job or self.job.stop.is_set() or self.closing:
            return None
        event, answer = threading.Event(), []
        if method not in ("item/commandExecution/requestApproval", "item/fileChange/requestApproval",
                          "item/tool/requestUserInput"):
            self.send_event("unsupported", method)
            return None
        conversation = self.job.conversation
        if conversation:
            conversation.pause("approval")
        try:
            self.send_event("request", (method, params, event, answer))
            while not event.wait(.2):
                if self.closing or not self.job or self.job.stop.is_set():
                    return None
            return answer[0] if answer else None
        finally:
            if conversation:
                conversation.resume("approval")

    def _codex_event(self, name, payload):
        job = self.job
        if name in ("connected", "attached", "fast_unavailable"):
            self.send_event(name, payload)
            return
        if not job or job.stop.is_set():
            return
        if name == "answer":
            answer, stamp = payload
            # The bubble strips cues for display/copy and retains them for manual replay.
            self.send_event("answer", answer)
            job.final_text = answer
            job.final_ready.set()
            if answer and not job.reply_started and job.settings.auto_speak:
                job.received = stamp
                job.reply_started = True
                self.audio.post(self._play, job, answer)
        elif name == "delta":
            delta, stamp = payload
            self.send_event("delta", style_tag(delta, partial=True)[1])
            if (job.settings.casual and job.settings.auto_speak and not job.settings.habits
                    and not job.reply_started):
                lead = early_phrase(delta)
                if lead:
                    job.received, job.lead, job.reply_started = stamp, lead, True
                    self.audio.post(self._play, job, delta)
            elif (not job.settings.casual and not job.settings.habits and job.settings.auto_speak
                  and not job.reply_started and not job.opening_requested
                  and not job.settings.voice.startswith(("google:", "volc:"))):
                # Only final-answer deltas are eligible. Do not speak or open
                # a device until the completed text confirms the first phrase.
                opening = complete_opening(delta)
                if opening:
                    job.opening_requested = True
                    self.audio.post(self._prepare_opening, job, opening, style_tag(delta)[0],
                                    read_guide(delta, job.settings))
        elif name == "progress":
            self.send_event("progress", payload)

    def _render_local(self, job, part, voice, speed, lang, focus=None):
        if not voice.startswith(("gsv:", "bvp:")):
            samples,hz = self.synth.speak(part, voice, speed, lang=lang)
            if (focus and voice.startswith("kokoro:") and lang in ("zh","en") and self.rec is not None
                    and not job.stop.is_set() and not self.closing):
                # Never load an ASR model for emphasis or wait for a long
                # recognition queue. This is optional and cannot fail a turn.
                pending = None
                try:
                    pending=self.predictor.submit(self.rec.stock_focus,samples,hz,part,focus)
                    samples=pending.result(timeout=.35)
                except Exception:
                    if pending is not None:
                        pending.cancel()
            return samples,hz
        self.synth.cancelled = job.stop
        try:
            return self.synth.speak(part, voice, speed, lang=lang, **({"focus": focus} if focus else {}))
        finally:
            self.synth.cancelled = None

    def _render_reply(self, job, part, voice, speed, lang, focus=None):
        """Try the selected voice on every new turn, even after a failed preload.

        Only a memory failure may use the Windows voice. Previews and replays
        must always identify the selected voice correctly. Never resend a turn.
        """
        from .runtime import adaptive_memory_enabled, allows_memory, allocation_failure, SpeechMemoryLow
        from . import system_voice
        if not job.system_speech:
            try:
                result = self._render_local(job, part, voice, speed, lang, **({"focus":focus} if focus else {}))
            except (RuntimeError, OSError, MemoryError) as exc:
                if (not adaptive_memory_enabled() or not allocation_failure(exc)
                        or job.kind not in ("typed", "listen", "hold")
                        or job.stop.is_set() or self.closing):
                    raise
                problem = str(exc)
            else:
                if job.settings.voice == voice:
                    self._app_readers_cold = False
                    if self._deferred == "output":
                        self._deferred = ""
                        self.send_event("audio_ready_again")
                return result
        else:
            problem = ""
        if job.stop.is_set() or self.closing:
            raise InterruptedError("Stopped")
        if not allows_memory(commit=480, physical=160):
            raise SpeechMemoryLow(problem or "内存不足。 / Low memory.")
        try:
            from .engines import trim
            samples, hz = system_voice.render(part, lang, speed, job.stop)
            samples = trim(samples, hz)
        except (system_voice.Unavailable, MemoryError, OSError, ValueError) as exc:
            raise SpeechMemoryLow(problem or "暂无可用的本地语音。 / No local voice available.") from exc
        if not job.system_speech:
            self.send_event("system_speech", lang)
        job.system_speech = True
        return samples, hz

    def _prepare_opening(self, job, sentence, tone, guide=None):
        """One short PCM buffer on the owning worker. Never cache across turns."""
        if (self.closing or self.job is not job or job.stop.is_set() or job.final_ready.is_set()
                or not self.synth or not self.settings.auto_speak):
            return
        cfg = job.settings
        try:
            text = spoken_reply(sentence, cfg)[0]
            part, voice, lang, delivery, _ = next(phrases(text, cfg, job.language, self.gpu, tone, guide=guide))
            if voice.startswith(("google:", "volc:")) or job.final_ready.is_set():
                return
            speed = max(.68, min(1.55, cfg.speed * delivery.rate))
            self.synth.casual = cfg.casual
            key = (part, voice, speed, lang, delivery.focus)
            audio, rate = self._render_local(job, *key)
            if self.job is job and not job.stop.is_set() and not self.closing:
                job.opening_audio = (key, audio, rate)
        except Exception:
            # A failed prediction cannot fail the real turn. Normal playback
            # will retry after receiving and checking the authoritative text.
            return

    def preview(self, text="", voice=None, *, speed=None, volume=None, output=None, settings=None, language=""):
        job = self._new_job("replay" if text else "preview")
        if not job:
            return
        if settings is not None:
            job.settings = copy.deepcopy(settings)
        if language:
            job.settings.reading_language = language
        if voice:
            job.settings.voice = voice
        if speed is not None:
            job.settings.speed = speed
        if volume is not None:
            job.settings.volume = volume
        if output is not None:
            job.settings.output = output
        if not text:
            text = "Hi, how can I help you today?" if job.settings.en else "你好，今天想聊些什么？"
            selected = job.settings.reading_language
            if selected == "auto":
                key = job.settings.voice
                if key == "google:translate" and job.settings.en:
                    selected = "en"
                elif key.startswith(("yue:", "piper:", "google:", "volc:")):
                    selected = library.native_language(key)
                elif key.partition(":")[0] in library.CONVERTERS:
                    preferred = library.preview_language(key, TTS_HOME, job.settings.cross_language)
                    if preferred != "zh":
                        selected = preferred
            if selected in library.CUES:
                text = library.CUES[selected]
                job.settings.reading_language = selected
        self.send_event("phase", "synth")
        self.audio.post(self._play, job, text)

    def _playback_parts(self, job, answer):
        cfg = job.settings
        if job.lead:
            # Only the protocol's final_answer deltas reach this point. Never speak a progress update.
            lead = clean(job.lead)
            self.send_event("spoken", lead)
            yield from phrases(lead, cfg, job.language, self.gpu, style_tag(answer)[0],
                               guide=read_guide(answer,cfg))
            while not job.final_ready.wait(.025):
                if job.stop.is_set() or self.closing:
                    return
                # The model can pause for a tool call after the first phrase.
                # Release the device as soon as that audio has finished.
                player = getattr(self, "_playing", None)
                if player and player.stream and player.drained:
                    player.close()
            if not job.final_text or job.stop.is_set():
                return
            spoken, tag = spoken_reply(job.final_text, cfg)
            self.send_event("spoken", spoken)
            if not spoken.startswith(lead):
                return  # The authoritative final text replaced an earlier streamed clause.
            rest = spoken[len(lead):].strip()
            if rest:
                cue=read_guide(job.final_text,cfg)
                if cue and cue.following and cue.text == lead.rstrip("。？！?!…."):
                    from dataclasses import replace
                    next_tag,next_cue=cue.following[0]
                    yield from phrases(rest,cfg,job.language,self.gpu,next_tag,
                                       guide=replace(next_cue,following=cue.following[1:]))
                else:
                    yield from phrases(rest, cfg, job.language, self.gpu, "")
        else:
            spoken, tag = spoken_reply(answer, cfg)
            self.send_event("spoken", spoken)
            yield from phrases(spoken, cfg, job.language, self.gpu, tag, guide=read_guide(answer,cfg))

    def _play(self, job, answer):
        from .runtime import allows_memory, SpeechMemoryLow
        player = None
        try:
            if job.stop.is_set():
                return
            cfg = job.settings
            delayed = (self._deferred == "all" and job.kind == "typed"
                       and (self.synth is None or self.player is None))
            if delayed and not allows_memory(commit=840, physical=256):
                raise SpeechMemoryLow("系统余量不足。 / Low memory.")
            from .audio import Player
            from .effects import apply
            if delayed:
                # Text can arrive while a cold ASR load is postponed. The
                # mixer and player are lazy. Neither opens a capture endpoint.
                from .engines import Synthesizer
                if self.synth is None:
                    self.synth = Synthesizer()
                    self.gpu = self.synth.using_gpu
                if self.player is None:
                    self.player = Player(cfg.output, cfg.volume / 100., self.silent)
            if self.synth is None or self.player is None:
                raise RuntimeError("Voice engine unavailable")
            player = self.player
            self.synth.casual = cfg.casual
            if cfg.output != self.player.device:
                player = Player(cfg.output, silent_test=self.silent)
            player.gain = cfg.volume / 100.
            self._playing = player
            self.send_event("phase", "synth")
            for i, (part, voice, lang, delivery, final) in enumerate(self._playback_parts(job, answer)):
                if i == 0 and voice != cfg.voice:
                    self.send_event("native", lang)
                if job.stop.is_set():
                    break
                started = clock()
                speed = max(.68, min(1.55, cfg.speed * delivery.rate))
                if voice.startswith(("volc:", "google:")):
                    from . import services, voicepack
                    pack = voicepack.get(TTS_HOME,voice)
                    if not services.supports(voice, lang) or not pack or pack.meta["kind"]!="service":
                        raise services.ServiceError("云端音色不可用。 / Cloud voice unavailable.")
                    result = services.speak(cfg,part,voice,speed,job.stop,lang=lang)
                    if result is None:
                        break
                    audio,rate = result
                else:
                    opening, job.opening_audio = job.opening_audio, None
                    try:
                        key = (part, voice, speed, lang, delivery.focus)
                        if i == 0 and opening is not None and opening[0] == key:
                            _, audio, rate = opening
                        else:
                            audio, rate = self._render_reply(job, *key)
                    except InterruptedError:
                        if job.stop.is_set():
                            break
                        raise
                    finally:
                        opening = None
                audio = apply(audio, rate, cfg, delivery, final)
                generated = clock()
                self._check_provider()
                if voice == cfg.voice and not job.system_speech:
                    self._current_voice = cfg.voice
                if job.stop.is_set():
                    break
                if i == 0 and job.conversation:
                    job.conversation.pause("playback")
                player.enqueue(audio, rate, first=(i==0))
                if i == 0:
                    if player.mapped:
                        self.send_event("output_warning", "mapper")
                    self.send_event("phase", "speaking")
                    deadline = clock() + 1.0
                    while player.first is None and not job.stop.wait(.002) and clock() < deadline:
                        pass
                    if player.first and job.received and job.sent:
                        before = (job.sent-job.last_sound) if job.last_sound else 0
                        after = player.first-job.received
                        self.send_event("timing", {
                            "local": round((before+after)*1000), "asr_wait": job.asr_ms,
                            "tts": round(after*1000), "codex": round((job.received-job.sent)*1000),
                            "dispatch": round((started-job.received)*1000),
                            "generate": round((generated-started)*1000),
                            "device": round((player.first-generated)*1000),
                            "queue": round((job.dispatched-job.accepted)*1000) if job.accepted else 0,
                            "mic": bool(job.last_sound)})
            if not job.stop.is_set():
                player.wait()
            else:
                player.stop()
        except SpeechMemoryLow as exc:
            if job.kind not in ("typed", "listen", "hold"):
                job.error = str(exc)
            else:
                self.send_event("playback_skipped")
                self._release_idle_voices(job.settings.voice)
            if player:
                player.stop()
        except Exception as exc:
            job.error = self._speech_error(exc)
            if getattr(self, "_playing", None):
                self._playing.stop()
        finally:
            job.opening_audio = None
            self._playing = None
            if player is not None:
                try:
                    player.close()
                except Exception as exc:
                    job.error = job.error or str(exc)
            if self.player:
                self.player.gain = self.settings.volume / 100.
            if not self.closing:
                self._last_language = job.language
                self._release_idle_voices(self.settings.voice, job.language)
            if job.conversation:
                job.conversation.resume("playback")
            job.audio_done.set()
            if job.kind in ("preview", "replay"):
                self._complete(job, "cancel" if job.stop.is_set() else ("error" if job.error else "ok"))

    def stop(self):
        job = self.job
        if job:
            conversation = job.conversation
            active = conversation.stop() if conversation else True
            job.stop.set()
            job.opening_audio = None
            job.final_ready.set()
            if active:
                self.codex.cancel()
            player = getattr(self, "_playing", None)
            if player:
                player.stop()
            if self.job:
                self.send_event("phase", "stopping")

    def _release_audio(self):
        # The microphone thread clears the controller reference as soon as
        # its stream is released. Join the same conversation we inspected.
        conversation = self._handsfree
        if conversation and conversation.worker:
            conversation.worker.thread.join(2.)
        self.predictor.shutdown(wait=True, cancel_futures=True)
        if self.player:
            self.player.close()
        if self.rec:
            self.rec.close()
        if self.synth and self.synth.converter:
            self.synth.converter.close()

    def close(self):
        if self.closing:
            return
        self.closing = True
        self.stop()
        self.network.finish()
        self.audio.post(self._release_audio)
        self.audio.finish()
        if self.codex.active:
            self.network.thread.join(.4)
        self.codex.close()
        self.audio.thread.join(1.5)
