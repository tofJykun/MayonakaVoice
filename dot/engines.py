"""Local inference. Each engine is owned by one worker and kept warm."""
from __future__ import annotations

from dataclasses import dataclass
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import re
import sys
from functools import lru_cache

import numpy as np
from . import library, voicepack
from .runtime import (setup, allows_memory, require_memory, SpeechMemoryLow, allocation_failure,
                      adaptive_memory_enabled, voice_load_cost)

CUDA = setup()
import sherpa_onnx as so

from .paths import ASR_HOME, TTS_HOME, fst_path
SENSE = ASR_HOME / "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"
XASR = ASR_HOME / "sherpa-onnx-x-asr-zipformer-transducer-zh-en-punct-int8-2026-06-03"
KOKORO = TTS_HOME / "kokoro-multi-lang-v1_1"
MELO = TTS_HOME / "vits-melo-tts-zh_en"
YUE = TTS_HOME / "vits-cantonese-hf-xiaomaiiwn"
SUPER = TTS_HOME / "sherpa-onnx-supertonic-3-tts-int8-2026-05-11"
RVC = TTS_HOME / "rvc"
RATE = 16000
_CPU_CONFIG = Path(__file__).resolve().parents[1] / "assets/cpu.conf"
CPU_PROVIDER = "cpu:" + str(_CPU_CONFIG) if _CPU_CONFIG.is_file() else "cpu"
_COMPACT_CONFIG = _CPU_CONFIG.with_name("asr-compact.conf")
_JP_PART = r"\u3041-\u30ff\u3400-\u9fff々"
_JP_GAPS = re.compile(rf"(?<=[{_JP_PART}])[ \t]+(?=[{_JP_PART}0-9])|(?<=[0-9])[ \t]+(?=[{_JP_PART}])")


def required(path: Path) -> str:
    if not path.exists():
        raise FileNotFoundError(str(path))
    return str(path)


def _recognizer(factory, path, key, **options):
    """Keep both recognizers loaded, letting Windows reclaim clean weight pages."""
    from .model_index import on_disk
    original = required(path)
    if adaptive_memory_enabled() and _COMPACT_CONFIG.is_file():
        with on_disk(path) as index:
            if index != path:
                try:
                    return factory(**{key: str(index)}, provider="cpu:" + str(_COMPACT_CONFIG), **options)
                except (RuntimeError, OSError) as exc:
                    # The normal reader still works on older runtimes or file systems.
                    if allocation_failure(exc):
                        raise SpeechMemoryLow(str(exc)) from exc
    # A missing or read-only index costs more private memory. Check just
    # before constructing the original model, including on an ACL denial.
    require_memory(512, active=True)
    return factory(**{key: original}, provider=CPU_PROVIDER, **options)


@dataclass(frozen=True)
class Transcript:
    text: str
    language: str
    event: str
    alternate: str = ""
    corroborated: bool = False


class Recognizer:
    def __init__(self, threads: int | None = None, dual=True):
        from .runtime import asr_threads
        # In the matched FLEURS runs a second four-worker pool consumed
        # more CPU with no improvement over two workers on the bilingual side.
        mix_threads = threads if threads is not None else min(2, os.cpu_count() or 2)
        if threads is None:
            threads = asr_threads() if dual else mix_threads
        require_memory(192, active=True)
        self.rec = _recognizer(so.OfflineRecognizer.from_sense_voice, SENSE / "model.int8.onnx",
                               "model", tokens=required(SENSE / "tokens.txt"),
                               num_threads=threads, language="auto", use_itn=True)
        self.mix = None
        self._mix_threads = mix_threads
        self.mix_pending = dual and (XASR / "tokens.txt").exists()
        self.ensure_bilingual()

    def ensure_bilingual(self):
        """Activate a previously deferred reader without reloading SenseVoice."""
        if not self.mix_pending or not allows_memory(commit=2304):
            return False
        try:
            mix = _recognizer(
                so.OfflineRecognizer.from_transducer, XASR / "encoder-epoch-99-avg-1.int8.onnx", "encoder",
                decoder=required(XASR / "decoder-epoch-99-avg-1.onnx"),
                joiner=required(XASR / "joiner-epoch-99-avg-1.int8.onnx"),
                tokens=required(XASR / "tokens.txt"), num_threads=self._mix_threads)
        except (MemoryError, OSError, RuntimeError) as exc:
            if adaptive_memory_enabled() and allocation_failure(exc):
                return False
            raise
        self._pool = ThreadPoolExecutor(1, thread_name_prefix="dot-bilingual")
        self.mix = mix
        self.mix_pending = False
        return True

    @staticmethod
    def _infer(model, x):
        stream = model.create_stream()
        stream.accept_waveform(RATE, x)
        model.decode_stream(stream)
        return stream.result

    def decode(self, samples: np.ndarray) -> Transcript:
        x = np.ascontiguousarray(samples, dtype=np.float32)
        if len(x) < 1600 or np.max(np.abs(x)) < 0.001:
            return Transcript("", "", "")
        mixed = self._pool.submit(self._infer, self.mix, x) if self.mix else None
        r = self._infer(self.rec, x)
        lang = str(r.lang).strip("<|>")
        event = str(r.event).strip("<|>")
        text = re.sub(r"<\|[^|]+?\|>", "", r.text).strip()
        if lang == "ja":
            # Some SenseVoice segments insert token separators inside Japanese
            # words. Keep spaces in Latin names, code and separate numbers.
            text = _JP_GAPS.sub("", text)
        alternate = ""
        corroborated = False
        if mixed is not None and lang in ("zh","en"):
            try:
                candidate = mixed.result().text.strip()
            except Exception:
                candidate = ""
            if candidate and re.search(r"[a-zA-Z0-9\u3400-\u9fff]", candidate):
                from .speech_text import agree_on_end
                corroborated = agree_on_end(text, candidate)
                alternate = text if candidate != text else ""
                text = candidate
        if event.lower() in ("nospeech", "bgm", "music", "applause", "laughter"):
            text = alternate = ""
        return Transcript(text, lang, event, alternate, bool(text and corroborated))

    def warm(self):
        for engine in (self.rec, self.mix):
            if engine:
                self._infer(engine, np.zeros(8000, np.float32))

    def stock_focus(self, samples, hz, text, focus):
        """One short local alignment, on the same queue as ordinary recognition."""
        if (not .4<=len(samples)/hz<=6 or not allows_memory(commit=1152,physical=384)
                or not re.fullmatch(r"[\u3400-\u9fff]{4,40}[。？！]?|[A-Za-z][A-Za-z '’-]{3,147}[.!?]?",text)):
            return samples
        import soxr
        from .word_focus import timed_focus
        x=soxr.resample(samples,hz,16000)
        result=self._infer(self.rec,x)
        return timed_focus(samples,hz,text,focus,result.tokens,result.timestamps)

    def close(self):
        if self.mix:
            self._pool.shutdown(wait=False, cancel_futures=True)


def detector(silence_ms: int = 320):
    cfg = so.VadModelConfig()
    cfg.sample_rate = RATE
    cfg.silero_vad.model = required(ASR_HOME / "silero_vad.onnx")
    cfg.silero_vad.min_silence_duration = silence_ms / 1000
    cfg.silero_vad.min_speech_duration = 0.128
    cfg.silero_vad.max_speech_duration = 28
    cfg.silero_vad.threshold = 0.46
    return so.VoiceActivityDetector(cfg, buffer_size_in_seconds=45)


def build_tts(backend: str, threads: int = 4, *, gpu=True, bank=None):
    if backend == "kokoro" and adaptive_memory_enabled() and not (CUDA and gpu):
        from .model_index import on_disk
        original = KOKORO / "model.onnx"
        with on_disk(original) as index:
            if index != original:
                try:
                    return _build_tts(backend, threads, gpu=gpu, bank=bank, index=index)
                except (RuntimeError, OSError) as exc:
                    if allocation_failure(exc):
                        raise SpeechMemoryLow(str(exc)) from exc
                    require_memory(960)
    return _build_tts(backend, threads, gpu=gpu, bank=bank)


def _build_tts(backend: str, threads: int, *, gpu=True, bank=None, index=None):
    cfg = so.OfflineTtsConfig()
    cfg.model.num_threads = threads
    gpu_config = Path(__file__).resolve().parents[1] / "assets/cuda.conf"
    cfg.model.provider = ("cuda:" + str(gpu_config) if gpu_config.exists() else "cuda") if CUDA and gpu else CPU_PROVIDER
    cfg.max_num_sentences = 3 if backend == "melo" else 1
    if backend.partition(":")[0] in library.EXTRA:
        library.setup_vits(so, cfg, TTS_HOME, backend)
        cfg.model.provider = CPU_PROVIDER
    elif backend == "kokoro":
        p = KOKORO
        # Sherpa 2.0.4 merges entries but takes the maximum phrase length
        # from the last file. Keep the English supplement before the main
        # dictionaries so it cannot limit Chinese readings such as 地球 and 首都.
        cfg.model.kokoro = so.OfflineTtsKokoroModelConfig(
            model=required(index or p / "model.onnx"), tokens=required(p / "tokens.txt"),
            voices=required(bank or p / "voices.bin"),
            lexicon=",".join([fst_path(required(_CPU_CONFIG.parent/"mayonaka.lexicon")),
                              required(p/"lexicon-zh.txt"), required(p/"lexicon-us-en.txt")]))
        cfg.rule_fsts = ",".join(fst_path(required(p / (name + "-zh.fst"))) for name in ("phone", "date", "number"))
    elif backend == "melo":
        p = MELO
        cfg.model.vits = so.OfflineTtsVitsModelConfig(
            model=required(p / "model.onnx"), tokens=required(p / "tokens.txt"),
            lexicon=required(p / "lexicon.txt"))
        cfg.rule_fsts = ",".join(fst_path(required(p / (name + ".fst"))) for name in ("phone", "date", "number", "new_heteronym"))
    elif backend == "yue":
        from .cantonese import lexicon
        path = lexicon(TTS_HOME)
        cfg.model.vits = so.OfflineTtsVitsModelConfig(
            model=required(YUE / "vits-cantonese-hf-xiaomaiiwn.onnx"), tokens=required(YUE / "tokens.txt"),
            lexicon=required(path if path.is_file() else YUE / "lexicon.txt"))
        cfg.rule_fsts = fst_path(required(YUE / "rule.fst"))
    elif backend == "supertonic":
        cfg.model.provider = CPU_PROVIDER
        cfg.model.supertonic = so.OfflineTtsSupertonicModelConfig(
            duration_predictor=required(SUPER / "duration_predictor.int8.onnx"),
            text_encoder=required(SUPER / "text_encoder.int8.onnx"),
            vector_estimator=required(SUPER / "vector_estimator.int8.onnx"),
            vocoder=required(SUPER / "vocoder.int8.onnx"),
            tts_json=required(SUPER / "tts.json"), unicode_indexer=required(SUPER / "unicode_indexer.bin"),
            voice_style=required(SUPER / "voice.bin"))
    else:
        raise ValueError(backend)
    if not cfg.validate():
        raise RuntimeError(f"Invalid {backend} configuration")
    return so.OfflineTts(cfg)


def trim(samples: np.ndarray, rate: int) -> np.ndarray:
    """Clip leading/trailing digital quiet, leaving breath and consonant margins."""
    x = np.asarray(samples, dtype=np.float32)
    if not len(x) or not np.isfinite(x).all():
        raise ValueError("TTS returned invalid audio")
    peak = float(np.max(np.abs(x)))
    if peak < 0.0005:
        raise ValueError("TTS returned silence")
    active = np.flatnonzero(np.abs(x) > max(0.001, peak * 0.009))
    if not active.size:
        raise ValueError("TTS returned silence")
    i, j = max(0, active[0] - int(rate * .014)), min(len(x), active[-1] + int(rate * .058))
    y = x[i:j].copy()
    n = min(int(rate * .005), len(y) // 2)
    if n:
        y[:n] *= np.linspace(0, 1, n)
        y[-n:] *= np.linspace(1, 0, n)
    y *= min(1.7, 0.91 / peak)
    return y


@lru_cache(maxsize=1)
def japanese_reader():
    plugin = str(TTS_HOME / "japanese")
    if plugin not in sys.path:
        sys.path.append(plugin)
    try:
        from pykakasi import kakasi
        return kakasi()
    except ImportError:
        return None


def kana(text):
    reader = japanese_reader()
    if not reader:
        return text
    # Preserve greetings and contextual readings that are ambiguous in isolation.
    text = re.sub(r"今日は(?=[一-龥ぁ-んァ-ヶ])", "きょうは", text)
    return "".join(word["hira"] for word in reader.convert(text))


def light_mandarin(text, voice, lang):
    """Keep Latin words, numerals and special notation on the bilingual reader."""
    return (lang == "zh" and voice.startswith(("rvc:", "sovits:"))
            and re.search(r"[\u4e00-\u9fff]", text) is not None
            and re.fullmatch(r"[\u4e00-\u9fff，。、！？：；,.;:!?…\s]+", text) is not None)


class Synthesizer:
    def __init__(self, threads=None):
        # Six non-spinning workers on a high-core-count CPU reduced both
        # elapsed and CPU time in our speech test. Keep two on small systems
        # that can support it, then scale to a third of the logical cores.
        from .runtime import tts_threads
        self.threads = threads or tts_threads(CUDA)
        self.engines = {}
        self.converter = None
        self.force_cpu = False
        self.speaker_map = {}
        self.casual = False
        self.cancelled = None

    def refresh_voices(self, bank_changed=False):
        if self.converter:
            self.converter.close()
            self.converter = None
        for key in list(self.engines):
            if key.partition(":")[0] in (*library.EXTRA, "niao") or (key == "kokoro" and bank_changed):
                del self.engines[key]

    @property
    def using_gpu(self):
        return CUDA and not self.force_cpu

    def _reserve_load(self, cost):
        """Reclaim inactive readers on the owning worker before a cold load.

        Free physical memory can run out while the Windows commit limit
        still looks comfortable. Retest both budgets after each eviction.
        The selected converter holds separate state and remains loaded.
        """
        while True:
            try:
                require_memory(cost)
                return
            except SpeechMemoryLow:
                if not self.engines:
                    raise
            # Prefer keeping the shared bilingual reader for the next
            # sentence. Do not retain a local reference to the old model.
            old = next((k for k in self.engines if k != "kokoro"), "kokoro")
            del self.engines[old]

    def engine(self, key):
        if key.startswith("fanchen:"):
            key = "fanchen:0"
        if key not in self.engines:
            # Estimated peak *additional* commit while mapping and optimizing
            # the graph. Preserve the selected converter but drop idle readers
            # before a language switch when Windows is close to its limit.
            cost = {"kokoro": voice_load_cost("kokoro", self.using_gpu), "supertonic": 512,
                    "plus": 240, "laura": 320, "niao": 128}.get(key.partition(":")[0], 640)
            self._reserve_load(cost)
            if key.partition(":")[0] in library.EXTRA:
                # Do not retain a model for every speaker visited in the browser.
                for old in list(self.engines):
                    if old.partition(":")[0] in library.EXTRA and old != key:
                        del self.engines[old]
            if key.startswith("niao:"):
                from .niao import Voicebank
                for old in list(self.engines):
                    if old.startswith("niao:"):
                        del self.engines[old]
                pack = voicepack.get(TTS_HOME,key)
                if not pack:
                    raise ValueError("Missing .voma voicebank")
                self.engines[key] = Voicebank(pack.verify())
            elif key == "kokoro" and voicepack.managed(TTS_HOME):
                with voicepack.speaker_bank(TTS_HOME, KOKORO / "voices.bin", expected_rows=103) as (bank, mapping):
                    self.engines[key] = build_tts(key, self.threads, gpu=self.using_gpu, bank=bank)
                    self.speaker_map = mapping
            elif key in ("plus", "mms", "laura"):
                from .languages import PiperPlus, Korean, Laura
                self.engines[key] = {"plus": PiperPlus, "mms": Korean, "laura": Laura}[key]()
            else:
                self.engines[key] = build_tts(key, 2 if key == "supertonic" else self.threads, gpu=self.using_gpu)
        return self.engines[key]

    def speak(self, text: str, voice: str, speed: float = 1.08, *, lang="", focus=None):
        try:
            # An already prepared voice can speak short chunks with a much
            # smaller transient budget. New engines still check the full load.
            family = voice.partition(":")[0]
            hot = family in self.engines or voice in self.engines or (
                self.converter is not None and family in library.CONVERTERS)
            require_memory(192, active=hot)
            return self._render(text, voice, speed, lang, focus)
        except SpeechMemoryLow:
            raise
        except (RuntimeError, OSError, MemoryError) as exc:
            # A different application can consume GPU memory after the initial
            # driver check. Retry this local chunk once, never the Codex request.
            message = str(exc).casefold()
            gpu_error = any(k in message for k in ("cuda", "cudnn", "cublas", "failed to allocate"))
            if not self.using_gpu or not (gpu_error or allocation_failure(exc)):
                if adaptive_memory_enabled() and allocation_failure(exc):
                    raise SpeechMemoryLow(str(exc)) from exc
                raise
        # Leave the exception scope so the traceback cannot retain the GPU engine.
        self.force_cpu = True
        if self.converter:
            self.converter.close()
            self.converter = None
        self.engines.clear()
        # CUDA may release its workspace asynchronously. Allow one transient
        # chunk in addition to a full cold CPU load before trying the fallback.
        require_memory(voice_load_cost(family, False) + 192)
        return self._render(text, voice, speed, lang, focus)

    def _standalone_voice(self, reader):
        if reader.startswith("gsv:"):
            from .semantic import Voice
        else:
            from .bertvoice import Voice
        pack = voicepack.get(TTS_HOME, reader)
        if not pack:
            raise ValueError("Missing .voma speech model")
        if self.converter and (self.converter.engine != Voice.engine or self.converter.name != reader
                               or self.converter.fingerprint != pack.fingerprint):
            self.converter.close()
            self.converter = None
        if not self.converter:
            if not allows_memory(commit=3350):
                self.engines.clear()
            self._reserve_load(voice_load_cost(reader.partition(":")[0], self.using_gpu))
            self.converter = Voice(pack, gpu=self.using_gpu, threads=self.threads)
        return self.converter

    def prepare_reader(self, voice, lang):
        """Overlap a deferred local load with an actual network turn, without synthesizing."""
        if voice.startswith(("bvp:", "gsv:", "kokoro:")) and library.native(voice, lang):
            reader, target = library.recipe(TTS_HOME, voice, lang)
            if not target and reader == voice:
                if voice.startswith("kokoro:"):
                    self.engine("kokoro")
                else:
                    self._standalone_voice(voice)

    def _render(self, text, voice, speed, lang, focus=None):
        from .speech_text import pronounce
        if lang in ("zh", "en", "yue", ""):
            original = text
            text = pronounce(text)
            if text != original:
                focus = None
        reader, target = library.recipe(TTS_HOME, voice, lang)
        if reader.startswith(("gsv:", "bvp:")):
            model = self._standalone_voice(reader)
            kwargs = {"focus":focus} if focus and reader==voice else {}
            y,hz=model.speak(text,speed,cancelled=self.cancelled,lang=lang,**kwargs)
            return trim(y,hz),hz
        if target:
            conversion, name = target
            if self.converter is not None and self.converter.engine != conversion:
                self.converter.close()
                self.converter = None
            if self.converter is None:
                cost = 1280 if conversion in ("rvc", "sovits") else 384
                self._reserve_load(cost)
                if conversion == "rvc":
                    from .conversion import Converter
                    self.converter = Converter(RVC, gpu=self.using_gpu)
                elif conversion == "sovits":
                    from .conversion import SoftVC
                    self.converter = SoftVC(TTS_HOME / conversion, gpu=self.using_gpu)
                else:
                    from .tone import ToneConverter
                    self.converter = ToneConverter(TTS_HOME / conversion, gpu=self.using_gpu)
            if conversion == "openvoice":
                pack = voicepack.get(TTS_HOME, voice)
                self.converter.load(name, pack if pack and pack.meta.get("embedding") else None)
            else:
                if name != getattr(self.converter, "name", None):
                    self._reserve_load(448)
                self.converter.load(name)
        family, _, sid = reader.partition(":")
        if self.casual and target and light_mandarin(text, voice, lang):
            try:
                samples, hz = self.engine("plus").generate(text, speed, int(sid == "92"), lang="zh")
                samples = trim(samples, hz)
            except (KeyError, ImportError, ValueError, FileNotFoundError):
                pass  # Unavailable reader or unsupported phoneme. Preserve the complete text.
            else:
                samples, hz = self.converter.convert(samples, hz)
                return trim(samples, hz), hz
        if family == "niao":
            from .niao import supports
            if not supports(text):
                pack = voicepack.get(TTS_HOME, voice)
                if pack and pack.meta.get("embedding"):
                    return self._render(text,voice,speed,"en")
            samples, hz = self.engine(reader).generate(text,speed)
            return trim(samples,hz), hz
        if family in library.EXTRA:
            family, speaker = reader, library.speaker_id(reader)
        else:
            speaker = int(sid or 0)
        engine = self.engine(family)
        if family == "kokoro":
            speaker = voicepack.speaker_index(self.speaker_map, speaker)
        if family in ("plus", "mms", "laura"):
            out, rate = engine.generate(text, speed, speaker)
        else:
            audio = self._generate(engine, family, speaker, text, lang, speed)
            out, rate = audio.samples, audio.sample_rate
        out = trim(out, rate)
        if target:
            out, rate = self.converter.convert(out, rate)
            out = trim(out, rate)
            if voice.startswith(("profile:","gsv:","bvp:")) and pack and pack.meta.get("approx") is True:
                from .effects import match_pitch
                out = match_pitch(out, rate, pack.meta.get("f0"))
        return out, rate

    def _generate(self, engine, family, speaker, text, lang, speed):
        if not (0 <= speaker < max(1, engine.num_speakers)):
            raise ValueError("Voice ID out of range")
        if family in ("kokoro", "melo") and lang in ("zh", "en") and any(c.isdigit() for c in text):
            # The bundled Mandarin normalizer also runs on English. Expand
            # quantities here, after choosing the language and before inference.
            from .quantities import expand
            text = expand(text, lang)
        if family == "kokoro" and re.search("[A-Za-z]", text):
            from .speech_text import audible_english
            text = audible_english(text, KOKORO/"lexicon-us-en.txt", _CPU_CONFIG.parent/"mayonaka.lexicon")
        if family.startswith("piper:") and family not in ("piper:xiao_ya", "piper:chaowen"):
            audio = library.piper_generate(so, TTS_HOME, engine, family, text, speed)
        elif family == "supertonic":
            if lang not in ("ja", "ko"):
                raise ValueError("A Japanese or Korean reading is required")
            cfg = so.GenerationConfig()
            cfg.sid = speaker
            cfg.num_steps = 4
            cfg.speed = min(1.25, speed / 1.08)
            cfg.extra["lang"] = lang
            audio = engine.generate(kana(text) if lang == "ja" else text, cfg)
        else:
            if family == "yue":
                from .cantonese import encode
                text = encode(text, TTS_HOME)
            audio = engine.generate(text=text, sid=speaker, speed=speed)
        return audio
