"""Local speaker inventory. User preferences contain only stable, allowlisted IDs."""
from __future__ import annotations

import json
import re
import threading
import unicodedata
from . import voicepack
from functools import lru_cache
from pathlib import Path

PIPER = {
    "xiao_ya": "zh_CN-xiao_ya-medium",
    "chaowen": "zh_CN-chaowen-medium",
    "amy": "en_US-amy-medium",
    "lessac": "en_US-lessac-medium",
    "ryan": "en_US-ryan-medium",
    "kristin": "en_US-kristin-medium",
    "joe": "en_US-joe-medium",
    "ljspeech": "en_US-ljspeech-medium",
    "alan": "en_GB-alan-medium",
    "jenny_dioco": "en_GB-jenny_dioco-medium",
    "cori": "en_GB-cori-medium",
    "alba": "en_GB-alba-medium",
    "thorsten": "de_DE-thorsten-medium",
    "ramona": "de_DE-ramona-low",
    "davefx": "es_ES-davefx-medium",
    "siwis": "fr_FR-siwis-medium",
    "tom": "fr_FR-tom-medium",
    "paola": "it_IT-paola-medium",
    "riccardo": "it_IT-riccardo-x_low",
    "faber": "pt_BR-faber-medium",
    "irina": "ru_RU-irina-medium",
    "dmitri": "ru_RU-dmitri-medium",
    "ronnie": "nl_NL-ronnie-medium",
    "gosia": "pl_PL-gosia-medium",
    "fettah": "tr_TR-fettah-medium",
    "priyamvada": "hi_IN-priyamvada-medium",
    "kareem": "ar_JO-kareem-medium",
    "huayan": "zh_CN-huayan-medium",
}
# Each checkpoint is fine-tuned separately, even when it uses the same speaker index.
CAST = {
    "eula": ("优菈", "Eula", 124),
    "keqing": ("刻晴", "Keqing", 115),
    "theresa": ("德丽莎", "Theresa", 193),
    "bronya": ("理之律者", "Bronya", 193),
    "abyssinvoker": ("深渊使徒", "Abyss Invoker", 94),
    "echo": ("回声", "Echo", 93),
    "zenyatta": ("禅雅塔", "Zenyatta", 93),
    "doom": ("末日铁拳", "Doomfist", 93),
}
NAMES = {"huayan": "Huayan", "xiao_ya": "小雅", "chaowen": "超文", "ljspeech": "LJ Speech",
         "jenny_dioco": "Jenny Dioco", "siwis": "SIWIS", "davefx": "DaveFX"}
LANGUAGES = {"zh": ("普通话", "Mandarin"), "en": ("英语", "English"), "ja": ("日语", "Japanese"),
             "ko": ("韩语", "Korean"), "yue": ("粤语", "Cantonese"), "de": ("德语", "German"),
             "es": ("西班牙语", "Spanish"), "fr": ("法语", "French"), "it": ("意大利语", "Italian"),
             "pt": ("葡萄牙语", "Portuguese"), "ru": ("俄语", "Russian"), "nl": ("荷兰语", "Dutch"),
             "pl": ("波兰语", "Polish"), "tr": ("土耳其语", "Turkish"), "hi": ("印地语", "Hindi"),
             "ar": ("阿拉伯语", "Arabic")}
CUES = {
    "zh": "你好，今天阳光很好。准备好了，我们就开始吧。",
    "en": "Hello, it's good to hear from you. How can I help today?",
    "ja": "こんにちは。今日はどんなお話をしましょうか。",
    "ko": "안녕하세요. 오늘은 어떤 이야기를 해 볼까요?",
    "yue": "你好，今日天氣幾好。你想同我傾啲咩呀？",
    "de": "Hallo, schön von dir zu hören. Wie kann ich dir heute helfen?",
    "es": "Hola, me alegra saludarte. ¿En qué puedo ayudarte hoy?",
    "fr": "Bonjour, le ciel est bleu ce matin. Comment puis-je vous aider ?",
    "it": "Ciao, che bella giornata. Come posso aiutarti oggi?",
    "pt": "Olá, que bom ouvir a sua voz. Como posso ajudar hoje?",
    "ru": "Привет, сегодня хороший день. Чем я могу вам помочь?",
    "nl": "Hallo, fijn om je te horen. Waar kan ik je vandaag mee helpen?",
    "pl": "Dzień dobry, miło cię słyszeć. Jak mogę dzisiaj pomóc?",
    "tr": "Merhaba, bugün hava çok güzel. Size nasıl yardımcı olabilirim?",
    "hi": "नमस्ते, आज का दिन बहुत अच्छा है। मैं आपकी क्या मदद कर सकती हूँ?",
    "ar": "مرحبا، اليوم جميل. كيف يمكنني أن أساعدك؟",
}
BASE_SPEAKER = {PIPER[key][:2]: key for key in ("thorsten", "davefx", "siwis", "paola", "faber",
                "irina", "ronnie", "gosia", "fettah", "priyamvada", "kareem")}
CONVERTERS = ("rvc", "sovits", "gsv", "bvp", "openvoice", "profile")
EXTRA = ("piper", "cast", "fanchen")


def voice_path(home: Path, key: str) -> Path:
    family, name = key.split(":", 1)
    if family == "piper":
        stem = PIPER[name]
        if name == "huayan":
            return home / "chinese" / ("vits-piper-" + stem)
        return home / "piper" / ("vits-piper-" + stem + "-int8")
    if family == "fanchen" and name.isdigit() and 0 <= int(name) < 187:
        return home / "chinese/vits-zh-hf-fanchen-C"
    if family == "cast" and name in CAST:
        return home / "chinese" / ("vits-zh-hf-" + name)
    raise ValueError("Unknown speech pack")


def native_language(voice):
    family, name = voice.split(":", 1)
    if family == "piper":
        return PIPER[name][:2]
    if family == "yue":
        return "yue"
    if family == "kokoro" and int(name) < 3:
        return "en"
    return "zh"


def preview_language(voice, home, cross=True):
    """Honor an imported voice's preferred language without requiring add-ons at startup."""
    if voice.partition(":")[0] in CONVERTERS:
        pack = voicepack.get(home, voice)
        lang = pack.meta.get("lang") if pack else None
        if lang in ("zh", "en"):
            return lang
        if cross and lang == "ja" and (home / "piper-plus/base.onnx").is_file():
            return lang
        if cross and lang == "ko" and (home / "laura/model.onnx").is_file():
            return lang
    return native_language(voice)


def native_reader(lang, male=False):
    if lang == "yue":
        return "yue:0"
    if lang in ("ja", "ko"):
        return "supertonic:5" if male else ("supertonic:4" if lang == "ja" else "supertonic:0")
    if lang in BASE_SPEAKER:
        return "piper:" + BASE_SPEAKER[lang]
    return "kokoro:0" if lang == "en" else ("kokoro:92" if male else "kokoro:3")


def native(voice, lang):
    family = voice.partition(":")[0]
    if family == "bvp":
        return lang in ("zh", "en", "ja", "ko")
    if family == "supertonic":
        return lang in ("ja", "ko")
    if family in ("kokoro", "melo"):
        return lang in ("zh", "en")
    if family == "yue":
        return lang in ("zh", "yue")
    return lang == native_language(voice)


def masculine(voice, home):
    if voice == "niao:geping":
        return True
    if voice == "openvoice:kobe":
        return True
    if voice.startswith("kokoro:"):
        return int(voice.split(":")[1]) >= 58
    item = voicepack.get(home, voice)
    if item and item.meta.get("f0"):
        return item.meta["f0"] < 165
    return profiles(home).get(voice, {}).get("f0", 230) < 165


def recipe(home, voice, lang):
    """Resolve a reader and an optional timbre converter. Never convert a Supertonic voice."""
    family, name = voice.split(":", 1)
    if family not in CONVERTERS and family != "profile" and (not lang or native(voice, lang)):
        return voice, None
    if family == "bvp":
        if not lang or native(voice, lang):
            return voice, None
        pack = voicepack.get(home, voice)
        if not pack or not pack.meta.get("embedding"):
            return native_reader(lang, masculine(voice, home)), None
        target = "openvoice", "profile_bvp_" + name
    elif family == "gsv":
        if lang in ("zh",""):
            return voice, None
        target = "openvoice", "profile_gsv_" + name
    elif family == "profile":
        target = "openvoice", "profile_" + name
    elif family in CONVERTERS:
        target = family, name
    else:
        profile = profiles(home).get(voice, {})
        pack = voicepack.get(home, voice)
        if not profile.get("usable") and not (pack and pack.meta.get("embedding")):
            return native_reader(lang, masculine(voice, home)), None
        target = "openvoice", profile_id(voice)
    male = masculine(voice, home)
    if lang == "ja":
        reader = "plus:0" if family == "rvc" else f"plus:{int(male)}"
    elif lang == "ko":
        reader = "laura:0" if (home / "laura/model.onnx").is_file() else "mms:0"
    elif lang in BASE_SPEAKER or lang == "yue":
        reader = native_reader(lang, male)
    else:
        reader = "kokoro:92" if male else "kokoro:3"
    return reader, target


def profile_id(voice):
    family, name = voice.split(":", 1)
    if family not in (*EXTRA, "kokoro", "melo", "yue", "niao"):
        raise ValueError("No cross-language profile for this family")
    return family + "_" + name


@lru_cache(maxsize=4)
def profiles(home):
    try:
        doc = json.loads((home / "openvoice/profiles.json").read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else {}
    except (ValueError, OSError):
        return {}


def extras(home, en=False, *, complete=False):
    result = {}
    if all((home / "sovits" / (k + ".onnx")).is_file() for k in ("milky_green", "hubert")):
        result["sovits:milky_green"] = ("Milky Green · AI" if en else "明前奶绿 · AI 模拟") + "  ·  SoVITS"
    for name, labels in CAST.items():
        key = "cast:" + name
        if (voice_path(home, key) / (name + ".onnx")).is_file():
            result[key] = labels[int(en)] + "  ·  VITS"
    for name, stem in PIPER.items():
        key = "piper:" + name
        if not (voice_path(home, key) / (stem + ".onnx")).is_file():
            continue
        label = NAMES.get(name, name.title())
        if en and stem.startswith("zh_"):
            label = name.replace("_", " ").title()
        result[key] = f"{label}  ·  {stem[:5].replace('_', '-')}  ·  Piper"
    if (voice_path(home, "fanchen:0") / "vits-zh-hf-fanchen-C.onnx").is_file():
        info = profiles(home)
        for sid in range(187):
            key = f"fanchen:{sid}"
            ref = info.get(key, {})
            if not complete and not ref.get("usable"):
                continue
            f0 = ref.get("f0", 0)
            label = "Fanchen" if en else "凡尘"
            hz = f"  ·  {f0} Hz" if f0 else ""
            result[key] = f"{label} {sid:03d}{hz}  ·  VITS"
    return result


def speaker_id(key):
    family, name = key.split(":", 1)
    if family == "cast":
        return CAST[name][2]
    if family == "piper":
        return 0
    return int(name)


def setup_vits(so, cfg, home, key):
    from .paths import fst_path
    folder = voice_path(home, key)
    model = voicepack.graph(home, key, None)
    if model is None:
        model, = folder.glob("*.onnx")
    options = {"model": str(model), "tokens": str(folder / "tokens.txt")}
    if (folder / "lexicon.txt").is_file():
        options["lexicon"] = str(folder / "lexicon.txt")
        cfg.rule_fsts = ",".join(fst_path(folder / f"{k}.fst") for k in ("phone", "date", "number", "new_heteronym")
                                 if (folder / f"{k}.fst").is_file())
    cfg.model.vits = so.OfflineTtsVitsModelConfig(**options)
    cfg.model.provider = "cpu"
    cfg.model.num_threads = 3


_phoneme_lock = threading.Lock()


@lru_cache(maxsize=1)
def _bridge(home):
    # Open only the eSpeak extension, so Piper does not initialize a second ONNX runtime.
    import importlib.util
    base = home / "phonetics/piper_tts"
    spec = importlib.util.spec_from_file_location("espeakbridge", base / "espeakbridge.pyd")
    if not spec or not spec.loader:
        raise RuntimeError("Piper phoneme extension missing")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.initialize(str(base / "espeak-ng-data"))
    return module


@lru_cache(maxsize=64)
def _phoneme_voice(home, key):
    data, = voice_path(home, key).glob("*.onnx.json")
    return json.loads(data.read_text(encoding="utf-8"))["espeak"]["voice"]


def piper_generate(so, home, engine, key, text, speed):
    """sherpa-onnx 2.0 expects the external phonemes as one codepoint list per sentence."""
    with _phoneme_lock:
        lib = _bridge(home)
        lib.set_voice(_phoneme_voice(home, key))
        clauses = lib.get_phonemes(text)
    cfg = so.GenerationConfig()
    cfg.sid, cfg.speed = 0, speed
    sentences, current = [], []
    for phones, punctuation, end in clauses:
        ipa = re.sub(r"\([^)]*\)", "", phones) + punctuation
        current.extend(map(ord, unicodedata.normalize("NFD", ipa)))
        if end and current:
            sentences.append(current)
            current = []
        elif current:
            current.append(32)
    if current:
        sentences.append(current)
    if not sentences:
        raise ValueError("Piper returned no phonemes")
    cfg.phoneme_codepoints = sentences
    return engine.generate(text, cfg)
