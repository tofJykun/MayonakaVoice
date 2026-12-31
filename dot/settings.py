"""Per-install preferences. Raw microphone audio and transcript history are never saved here."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict, fields
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import sys

from .paths import ROOT, DATA, TTS_HOME
from .identity import saved_wake
from .wake import DEFAULT_MATCH, MATCH_MODES
PREFERENCES = DATA / "settings.json"
# Zero chooses a speech-aware endpoint. All other values are milliseconds.
PAUSE_MIN_MS, PAUSE_MAX_MS = 200, 3000
PAUSE_SUGGESTED_MS = 1200


def automatic_pause_ms(casual):
    return 288 if casual else 544


def valid_pause_ms(value):
    return type(value) is int and (value == 0 or PAUSE_MIN_MS <= value <= PAUSE_MAX_MS)


SPEAKERS = "af_maple af_sol bf_vale zf_001 zf_002 zf_003 zf_004 zf_005 zf_006 zf_007 zf_008 zf_017 zf_018 zf_019 zf_021 zf_022 zf_023 zf_024 zf_026 zf_027 zf_028 zf_032 zf_036 zf_038 zf_039 zf_040 zf_042 zf_043 zf_044 zf_046 zf_047 zf_048 zf_049 zf_051 zf_059 zf_060 zf_067 zf_070 zf_071 zf_072 zf_073 zf_074 zf_075 zf_076 zf_077 zf_078 zf_079 zf_083 zf_084 zf_085 zf_086 zf_087 zf_088 zf_090 zf_092 zf_093 zf_094 zf_099 zm_009 zm_010 zm_011 zm_012 zm_013 zm_014 zm_015 zm_016 zm_020 zm_025 zm_029 zm_030 zm_031 zm_033 zm_034 zm_035 zm_037 zm_041 zm_045 zm_050 zm_052 zm_053 zm_054 zm_055 zm_056 zm_057 zm_058 zm_061 zm_062 zm_063 zm_064 zm_065 zm_066 zm_068 zm_069 zm_080 zm_081 zm_082 zm_089 zm_091 zm_095 zm_096 zm_097 zm_098 zm_100".split()
ROLE_NAMES = {
    "tianyi": ("洛天依", "Luo Tianyi"),
    "miku": ("初音未来", "Hatsune Miku"),
    "miku_soft": ("初音未来 · 柔和", "Hatsune Miku · Mellow"),
    "teto": ("重音 Teto", "Kasane Teto"),
    "mambo": ("曼波 · 待兼唐怀瑟", "Mambo · Matikanetannhauser"),
}
DEFAULT_VOICE = "kokoro:3"
VOICE_UPGRADES = {
    "profile:vs_tianyi": "rvc:tianyi",
    "profile:vs_ling": "gsv:yuezheng_ling",
    "openvoice:kobe": "bvp:kobe",
    "profile:cinderella_cn": "gsv:cinderella_cn",
    "profile:worldfood_cn": "gsv:worldfood_cn",
}


def voices(en=False, *, services=False):
    from . import voicepack
    packs = voicepack.list_voices(TTS_HOME, en, services)
    if voicepack.managed(TTS_HOME):
        return packs
    catalog = stock_voices(en)
    catalog.update(packs)
    return catalog


def stock_voices(en=False):
    from .library import extras
    folder = TTS_HOME / "rvc"
    catalog = {}
    for key in (3, 58):
        catalog[f"kokoro:{key}"] = kokoro_name(key, en)
    for key, names in ROLE_NAMES.items():
        if (folder / f"{key}.onnx").is_file() and (folder / f"{key}.json").is_file():
            catalog["rvc:" + key] = names[int(en)] + "  ·  RVC"
    if all((TTS_HOME / "openvoice" / name).is_file()
           for name in ("kobe.npy", "portable.onnx", "tone_color_extract_model.onnx")):
        catalog["openvoice:kobe"] = "Kobe · AI  ·  OpenVoice" if en else "牢大（科比） · AI 模拟 · 本地"
    extended = extras(TTS_HOME, en)
    catalog.update({k: v for k, v in extended.items() if not k.startswith("fanchen:")})
    if folder.exists():
        for meta in sorted(folder.glob("*.json")):
            if meta.stem in ROLE_NAMES or not re.fullmatch(r"[a-z0-9_-]{1,64}", meta.stem):
                continue
            try:
                info = json.loads(meta.read_text(encoding="utf-8"))
                if (info.get("version") == "v2" and meta.with_suffix(".onnx").exists()
                        and info.get("sample_rate") in (32000, 40000, 48000)):
                    catalog["rvc:"+meta.stem] = str(info.get("name", meta.stem))[:48] + "  ·  RVC"
            except (OSError, ValueError, TypeError):
                continue
    if (TTS_HOME / "vits-melo-tts-zh_en/model.onnx").exists():
        catalog["melo:0"] = "MeloTTS  ·  " + ("Chinese / English" if en else "中英女声")
    if (TTS_HOME / "vits-cantonese-hf-xiaomaiiwn/lexicon.txt").is_file():
        catalog["yue:0"] = "Cantonese  ·  VITS" if en else "粤语女声  ·  VITS"
    for key in range(len(SPEAKERS)):
        catalog.setdefault(f"kokoro:{key}", kokoro_name(key, en))
    catalog.update(extended)
    return catalog


def kokoro_name(sid, en):
    name = SPEAKERS[sid]
    if sid < 3:
        return name[3:].title() + ("  ·  UK" if sid == 2 else "  ·  US")
    group = (("Chinese F" if en else "中文女声") if sid < 58 else ("Chinese M" if en else "中文男声"))
    return f"{group} {name[3:]}  ·  Kokoro"


@lru_cache(maxsize=256)
def _voice_label(voice, en):
    return voices(en, services=True).get(voice, voice)


def refresh_voices():
    from . import voicepack
    voicepack.clear()
    _voice_label.cache_clear()


@dataclass
class Settings:
    language: str = "zh"
    theme: str = "sky"
    color_canvas: str = "#FFFFFF"
    color_rail: str = "#CDE9F9"
    color_ink: str = "#172F43"
    font_family: str = ""
    voice: str = DEFAULT_VOICE
    cloud_voices: bool = False
    cloud_keys: str = field(default="", repr=False)
    mic: str = ""
    output: str = ""
    speed: float = 1.08
    volume: int = 86
    silence_ms: int = 0
    reserve_gpu: bool = False
    adaptive_memory: bool = False
    continuous: bool = True
    listen_ahead: bool = True
    review: bool = False
    review_app: bool = True
    app_wait_seconds: int = 0  # Zero waits indefinitely. Applies only to click-to-listen app input.
    auto_speak: bool = True
    full: bool = False
    cross_language: bool = True
    reading_language: str = "auto"
    proactive: bool = True
    wake_name: str = ""
    wake_aliases: str = ""
    wake_match: str = DEFAULT_MATCH
    wake_seconds: int = 5
    casual: bool = False
    casual_model: str = ""
    fast_tier: bool = False
    habits: bool = False
    prefix: str = ""
    suffix: str = ""
    sentence_suffix: str = ""
    replacements: dict = field(default_factory=dict)
    prosody: bool = True
    phrase_flow: bool = False
    tone: str = "auto"
    changer: bool = False
    effect: str = "custom"
    pitch: int = 0
    formant: int = 100
    last_thread: str = ""
    session_rules: dict = field(default_factory=dict)
    glossary: dict = field(default_factory=dict)
    speaker_filter: bool = False
    speaker_profile: str = field(default="", repr=False)
    speaker_threshold: float = .50

    def __post_init__(self):
        self.wake_name = saved_wake(self.wake_name, self.en)

    @property
    def en(self):
        return self.language == "en"

    @property
    def review_input(self):
        return self.review or (self.mic.startswith("app|") and self.review_app)

    @property
    def endpoint_ms(self):
        # Keep explicit pause settings stable on mode changes. In automatic
        # mode leave room for a breath in longer, task-oriented instructions.
        return self.silence_ms or automatic_pause_ms(self.casual)

    def label(self):
        return _voice_label(self.voice, self.en)

    def save(self, path=PREFERENCES):
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        doc = asdict(self)
        temp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(path)

    @classmethod
    def read(cls, path=PREFERENCES):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
            obj = cls()
            for f in fields(obj):
                if f.name in doc and type(doc[f.name]) is type(getattr(obj, f.name)):
                    setattr(obj, f.name, doc[f.name])
            obj.session_rules = {k:v for k,v in obj.session_rules.items()
                                 if re.fullmatch("[0-9a-f]{32}", k) and type(v) is int and 1 <= v <= 7}
            from . import colors
            if obj.theme not in (*colors.PRESETS, "custom"):
                obj.theme = colors.DEFAULT
            for field_name in colors.CUSTOM:
                key = "color_" + field_name
                if not colors.valid(getattr(obj,key)):
                    setattr(obj,key,getattr(colors.PRESETS[colors.DEFAULT],field_name))
            if not obj.font_family.isprintable() or len(obj.font_family)>100:
                obj.font_family = ""
            obj.speed = max(.75, min(1.45, obj.speed))
            obj.volume = min(100, max(5, obj.volume))
            obj.wake_name = saved_wake(obj.wake_name, obj.en)
            obj.wake_aliases = obj.wake_aliases.strip()[:256]
            if obj.wake_match not in MATCH_MODES:
                obj.wake_match = DEFAULT_MATCH
            obj.wake_seconds = max(2, min(12, obj.wake_seconds))
            if obj.app_wait_seconds not in range(0, 301, 5):
                obj.app_wait_seconds = 0
            obj.prefix, obj.suffix = obj.prefix[:64], obj.suffix[:64]
            obj.sentence_suffix = obj.sentence_suffix[:32]
            obj.replacements = {k[:64]: v[:96] for k, v in list(obj.replacements.items())[:80]
                                if k and isinstance(v, str)}
            from .delivery import STYLES, EFFECTS
            if obj.tone not in STYLES:
                obj.tone = "auto"
            if obj.effect not in EFFECTS:
                obj.effect = "custom"
            obj.pitch = max(-8, min(8, obj.pitch))
            obj.formant = max(78, min(125, obj.formant))
            if obj.speaker_threshold not in (.40, .50, .60):
                obj.speaker_threshold = .50
            available = voices(services=obj.cloud_voices)
            if obj.voice not in available:
                successor = VOICE_UPGRADES.get(obj.voice)
                obj.voice = successor if successor in available else default_voice()
            from .library import LANGUAGES
            if obj.reading_language not in LANGUAGES:
                obj.reading_language = "auto"
            if not valid_pause_ms(obj.silence_ms):
                obj.silence_ms = 0
            if not re.fullmatch(r"[\w./:-]{1,120}", obj.casual_model):
                obj.casual_model = ""
            obj.glossary = {k: v for k, v in obj.glossary.items() if k and isinstance(v, str)}
            return obj
        except (OSError, ValueError, TypeError, AttributeError):
            return cls(voice=default_voice())


def default_voice():
    """Recovery must never silently select an external service."""
    local = voices()
    return DEFAULT_VOICE if DEFAULT_VOICE in local else next(iter(local), DEFAULT_VOICE)
