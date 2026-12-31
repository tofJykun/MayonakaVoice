"""Shorten display text for speech without changing the original answer."""
from __future__ import annotations
import re
import unicodedata
from math import log
from functools import lru_cache
from pathlib import Path
import os

HAN = re.compile(r"[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7a3]")
KANA = re.compile(r"[\u3041-\u3096\u30a1-\u30fa]")
HANGUL = re.compile(r"[\uac00-\ud7a3\u1100-\u11ff]")
YUE_WORDS = re.compile(r"(?:唔|咗|佢|哋|喺|啱|咩|嘅|冇|睇|嗰|啲|畀|嘢|嚟|乜|咁|邊度)")


def mandarin_reading(text: str, position: int, token: str) -> str:
    """Correct a word in TONE3 output without modifying shared pinyin or wake dictionaries."""
    if token == "xie4" and text.startswith("解法", position):
        # A surname followed by a title is not the noun "solution".
        if not text.startswith(("法官", "法医", "法警", "法师", "法务"), position + 1):
            return "jie3"
    return token


def spoken_language(text: str, hint=""):
    """Choose a reading system using the reply itself first, then the ASR language."""
    if HANGUL.search(text):
        return "ko"
    if KANA.search(text):
        return "ja"
    if HAN.search(text):
        if hint == "yue" or YUE_WORDS.search(text):
            return "yue"
        return "ja" if hint == "ja" and len(text) < 9 else "zh"
    if re.search(r"[\u0400-\u052f]", text):
        return "ru"
    if re.search(r"[\u0600-\u06ff]", text):
        return "ar"
    if re.search(r"[\u0900-\u097f]", text):
        return "hi"
    if hint in ("zh", "yue", "ja", "ko") and re.search("[0-9]", text) and not any(c.isalpha() for c in text):
        return hint
    return "en"


_LATIN = {
    "es": r"[¿¡ñ]|\b(hola|buenos días|buenas tardes|gracias|cómo|estás|muy bien|puedo|tiempo)\b",
    "fr": r"[çœ]|\b(bonjour|merci|comment|voici|salut|vous|aujourd'hui|très|beaucoup|c'est)\b",
    "de": r"[ß]|\b(danke|bitte|guten|heute|kann ich|wie geht|ich|schön|willkommen|ist das)\b",
    "pt": r"[ãõ]|\b(olá|muito|obrigad[oa]|hoje|posso|você|bom dia|boa tarde)\b",
    "it": r"\b(ciao|grazie|buongiorno|posso aiutarti|oggi|buona|come stai|arrivederci)\b",
    "tr": r"[ışğ]|\b(merhaba|teşekkürler|bugün|nasılsın|günaydın)\b",
    "pl": r"[ąćęłńśźż]|\b(dzień|dobry|witam|cześć|jestem)\b",
    "nl": r"\b(goedemorgen|goedenavond|bedankt|graag|hoe gaat|vandaag|dank je|welkom)\b",
}


def reading_language(text, hint="", preferred="auto"):
    """Script detection takes priority. An explicit reading handles ambiguous Latin text or kanji."""
    from .library import LANGUAGES
    if preferred in LANGUAGES:
        return preferred
    lang = spoken_language(text, hint)
    if lang != "en":
        return lang
    for code, pattern in _LATIN.items():
        if re.search(pattern, text.casefold()):
            return code
    return "en"


def speech_plan(text, voice, *, hint="", fast=True, cross=False, preferred="auto"):
    """Return (text, voice, language) for each phrase without changing the displayed reply."""
    from .library import native, native_reader, masculine, CONVERTERS, EXTRA
    from .settings import TTS_HOME
    lang = reading_language(text, hint, preferred)
    family = voice.partition(":")[0]
    if family in ("google","volc"):
        from .services import supports
        if supports(voice, lang):
            # One request per spoken sentence. Do not send unsupported languages
            # or route text to another provider automatically.
            return [(text[i:i+200],voice,lang) for i in range(0,len(text),200)]
        voice = native_reader(lang, masculine(voice, TTS_HOME))
        family = voice.partition(":")[0]
        cross = False
    if not cross and family not in CONVERTERS and not native(voice, lang):
        voice = native_reader(lang, masculine(voice, TTS_HOME))
    elif not cross and family in CONVERTERS and not native(voice, lang) and (
            family in ("gsv","bvp") or lang not in ("zh", "en")):
        voice = native_reader(lang, masculine(voice, TTS_HOME))
    if lang in ("ja","ko"):
        chosen = voice
        rest = text.strip()
        plan = []
        while rest:
            count = (7 if cross and lang == "ko" else 10) if not plan else 18
            sentence = re.search(r"[。.!?！？](?=\s|\Z)",rest)
            if sentence and sentence.end() <= count+2:
                end = sentence.end()
            elif len(rest) <= count+2:
                end = len(rest)
            else:
                points = [m.end() for m in re.finditer(r"[、。,.!?！？]|\s+|(?<=[はがをでにとへ])",rest[:count+1]) if m.end() >= 5]
                end = points[-1] if points else count
            part, rest = rest[:end].strip(), rest[end:].strip()
            if re.search(r"\w",part):
                plan.append((part, chosen, lang))
        return plan
    converted = family in CONVERTERS or (cross and not native(voice, lang))
    # VITS on CPU and converted voices benefit from a shorter first phrase.
    if family in EXTRA and not converted:
        fast = False
    return [(part, voice, lang) for part in chunks(
        text, fast=fast, converted=converted, semantic=voice.startswith("gsv:") and lang == "zh",
        slow_conversion=voice.startswith(("rvc:", "sovits:")) and not fast and lang == "zh")]


BREAK = re.compile(r"(?<=[。！？!?；;])|(?<=\.)(?=\s|$)|[\r\n]+")
URL = re.compile(r"(?:https?://|www\.)[^\s\u3400-\u9fff。，！、？]+", re.I)
TECH = [
    (re.compile(r"(?i)\bcode+\s*x\b(?=\s*(?:会话|绘画|对话|客户端|窗口))"), "Codex"),
    (re.compile(r"(?i)codex\s*绘画(?=[。,.，?!？！\s]|$)"), "Codex 会话"),
    (re.compile(r"(?i)\bwindow\s*(?=系统)"), "Windows "),
    (re.compile(r"(?i)(?<=[用从])\s*get\s*(?=提交|拉取|推送|仓库|分支)"), " Git "),
    (re.compile(r"(?:拍方|拍风|拍桑|拍翻|拍on)(?=\s*(?:代码|脚本|程序|文件|版本|项目|语言|环境|编程|解释器|模块))", re.I), "Python "),
    (re.compile(r"(?:拍送|派送|拍散|拍放|开送|拍封|派森|派送恩|py散)(?=\s*(?:代码|脚本|程序|文件|版本|项目|语言|环境|编程|解释器|模块))", re.I), "Python "),
    (re.compile(r"(?<![a-z])(?:扣得克斯|扣德克斯|扣迪克斯|口代克斯|扣戴克斯|扣代克斯|扣得克思)(?![a-z])", re.I), "Codex"),
]


def pronounce(text):
    # Kokoro's Chinese lexicon skips unknown initialisms. Spell them out instead.
    text = re.sub(r"(?i)(?<![a-z])chatgpt(?![a-z])", "Chat G P T", text)
    text = re.sub(r"(?i)(?<![a-z])github(?![a-z])", "git hub", text)
    text = re.sub(r"(?i)(?<![a-z])openai(?![a-z])", "open A I", text)
    text = re.sub(r"(?<![A-Za-z])(?:GPU|CPU|API|PDF|AI|LLM|ASR|TTS|SQL|USB|URL|HTTP|HTTPS|HTML|CSS|UI|CLI|IDE|SDK|JSON|GPT|SSH|ID|ONNX|RTX|NLP|RAM|RVC|CSV|PNG|VRAM|CUDA)(?![A-Za-z])",
                  lambda m: " " + " ".join(m.group()) + " ", text, flags=re.I)
    return re.sub(r"[ \t]+", " ", text).strip()


@lru_cache(maxsize=1)
def _english_index(main, supplement):
    """Compact word membership, with neither a phoneme copy nor a Python set of 190k strings."""
    buckets = {}
    for path in (main, supplement):
        with path.open("rb") as source:
            for line in source:
                word, sep, _ = line.partition(b" ")
                if sep and word and len(word) <= 64:
                    prefix = word[:2]
                    bucket = buckets.get(prefix)
                    if bucket is None:
                        buckets[prefix] = bucket = bytearray(b"\n")
                    bucket.extend(word)
                    bucket.append(10)
    return buckets


_EN_WORD = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)*")
_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def audible_english(text, main, supplement):
    """Keep known Kokoro words intact. Spell unknown identifiers instead of dropping them."""
    text = re.sub(r"(?<=[a-zA-Z])[\u2018\u2019\u02bc](?=[a-zA-Z])", "'", text)
    try:
        buckets = _english_index(main, supplement)
    except OSError:
        # A reader already in memory may still work after a model folder was moved.
        return text

    def known(word):
        if len(word) <= 1:
            return True
        raw = word.lower().encode("ascii")
        return (b"\n"+raw+b"\n") in buckets.get(raw[:2], b"")

    def spoken(m):
        word = m[0]
        if known(word):
            return word
        # Split only unknown terms. A known product such as PowerShell has
        # a single dictionary reading. Avoid treating a possessive as "is".
        pieces = _CAMEL.split(word.replace("'", ""))
        return " ".join(s if known(s) else " ".join(s.upper()) for s in pieces if s)

    return _EN_WORD.sub(spoken, text)


def correct(text, glossary=None):
    for pattern, replacement in TECH:
        text = pattern.sub(replacement, text)
    if glossary:
        for before, after in glossary.items():
            if before:
                text = text.replace(before, after)
    return text.strip()


_HAN_OPENING = re.compile(r"^[\s，,。!?？!]*([\u3400-\u9fff]{2,8})[\s，,。!?？!]*([A-Za-z].*)$")
_EN_TOKEN = re.compile(r"[a-z]+(?:'[a-z]+)?", re.I)
_KEEP_INPUT = re.compile(
    r"\d|[不没无未勿别禁止停取消请要打关删开把给让将改读发译用说叫写问设做幺零一二两三四五六七八九十百千万亿]"
    r"|n't\b|\b(?:no|not|never|none|without|zero|one|two|three|four|five|six|seven|eight|nine|ten)\b",re.I)


def transcription_options(primary, other, lang):
    """Resolve one narrow language conflict without adding words or another recognition pass."""
    if not primary or not other:
        return primary, ""
    compact = lambda text: re.sub(r"[\W_]", "", unicodedata.normalize("NFKC", text).casefold())
    if compact(primary) == compact(other):
        return primary, ""
    # A bilingual decoder may turn the opening of a short English question
    # into a Chinese homophone. Never change a mixed-language insertion, a
    # number or a negative. Require the same complete English tail.
    if lang == "en" and not _KEEP_INPUT.search(primary+" "+other):
        mixed = _HAN_OPENING.fullmatch(primary)
        if (mixed and not HAN.search(mixed[2]) and re.fullmatch(r"[a-zA-Z' ,.!?-]+",other)
                and re.match(r"^(?:will|can|how|what|when|why|which|where|could|would|do|is|are|did)\b",other,re.I)):
            whole = _EN_TOKEN.findall(other.casefold())
            ending = _EN_TOKEN.findall(mixed[2].casefold())
            head_count = len(whole) - len(ending)
            if (2 <= len(ending) < len(whole) <= 12 and head_count <= 5
                    and abs(len(mixed[1])-head_count) <= 1 and whole[-len(ending):] == ending):
                from .wake import _sounds
                start = _sounds(mixed[1])
                initial = whole[0][0].replace("c","k")
                if start and start[0].startswith(initial):
                    return other,primary
    return primary,other


_OPENING = re.compile(
    r"(?:请你?帮我把|你能不能帮我|能否帮我把|(?:我想|能不能|麻烦你?)请你|我想请你帮我|"
    r"(?:请你?|麻烦你?|能不能)先把|我想问一下|我想知道|(?:请你?|麻烦你?)把|"
    r"(?:(?:hi|hey) )?(?:(?:can|could|would) you(?: please)?(?: help me with)?|"
    r"i(?:'d like| want) to know (?:if|whether)|i was wondering if you could))", re.I)


def agree_on_end(a, b):
    """Check two recognizers for agreement before reducing an automatic pause."""
    def normalize(value):
        return re.sub(r"[\W_]", "", unicodedata.normalize("NFKC", value).casefold())
    a, b = normalize(a), normalize(b)
    if not a or not b or max(len(a),len(b)) > 100:
        return False
    if a == b:
        return True
    # A spelling difference in a long sentence is tolerable only if its
    # opening and ending match. Do not forgive a changed number or negation.
    if min(len(a),len(b)) < 14 or a[:4] != b[:4] or a[-5:] != b[-5:]:
        return False
    if re.findall(r"[\d不没别无未]|not|never",a) != re.findall(r"[\d不没别无未]|not|never",b):
        return False
    from difflib import SequenceMatcher
    return SequenceMatcher(None,a,b,autojunk=False).ratio() >= .92


def closed_request(text):
    """Conservative local test for a complete question or a short direct instruction."""
    text = unicodedata.normalize("NFKC", text).strip()
    if (not text or incomplete_opening(text) or text[-1:] in (",", ";", ":", "、", "…")
            or re.search(r"[,;:、]|\b(?:because|if|unless|while|but|either)\b|如果|假如|要是|虽然|一旦|除非",text,re.I)):
        return False
    body = text.rstrip("!?。. ").strip()
    if HAN.search(body):
        s = re.sub(r"\s+", "", body)
        if not 4 <= len(s) <= 34 or re.search(
                r"(?:可以|需要|准备|如何|怎么|能否|请问|关于|或者|然后|但是|以及|还有|当时|开始|一个|一下|有没有|"
                r"[给在的到与而为和把从让将及跟就或再先并及向比于用想能要请着还很更该这那第共个])$",s):
            return False
        if re.search(r"(?:吗|么|呢|哪里|哪儿|几点了|多少|好不好|行不行|可以吗|对不对|怎么样)$",s):
            return True
        if re.match(r"^(?:为什么|哪里|哪种|哪个|什么|怎么|谁|请问|能不能|如何)",s) and text.endswith("?"):
            return True
        # A verb alone or a half-spoken qualifier is not sufficient.
        return bool(re.match(r"^(?:请(?:你)?|麻烦你|帮我|给我|能否)(?:帮我|给我|用.{1,5})?"
                             r"(?:打开|关闭|检查|看看|介绍|解释|朗读|翻译|总结|查找|播放|说说|提醒|告诉|"
                             r"把.+(?:转成|转换成|翻译成|复制到|保存到)).{2,}$",s))
    return (text.endswith("?") and 3 <= len(body.split()) <= 18 and
            bool(re.match(r"^(?:who|what|when|where|why|how|is|are|do|does|did|can|could|would|will)\b",body,re.I))
            and not re.search(r"\b(?:the|an?|and|or|to|me|my|your|i|you|of|at|with|for|in|by|from|on|it is)$",body,re.I))


def incomplete_opening(text):
    """Give a leading request fragment a little more time. Never rewrite its text."""
    s = re.sub(r"[^\w'\s]", "", text).strip()
    if HAN.search(s):
        s = re.sub(r"\s+", "", s)
    if _OPENING.fullmatch(s):
        return True
    # Ignore automatic punctuation on a short, syntactically unfinished
    # fragment. A bare topic or a complete yes/no answer needs no extension.
    return bool(re.search(r"(?:主要是因为|接下来请|接下来我要|如果你能|帮我把|我想把|我需要你|"
                          r"告诉我怎么|其中包括|比如说|分别是|之所以|然后再|先帮我|"
                          r"\b(?:and then|i want to|i need you to|because|in order to))$", s, re.I))


_RESPONSE = re.compile(
    r"好[的啊呀]?|哦+|对[的啊]?|是[的啊]?|[没不]有|没事|嗯+|行|可以|取消|停[止下]?|继续|"
    r"不[用要对]?|谢谢你?|再见|你好|早[上安]*|晚安|是吗|明白了|知道了|没问题|再来一次|"
    r"ok(?:ay)?|yes|no|sure|stop|go|thanks|thankyou|hello|bye|right|continue|cancel|"
    r"はい|いいえ|ありがとう(?:ございます)?|こんにちは|네|아니요|고맙습니다|감사합니다|안녕하세요")


def may_continue(text):
    """Leave room for a breath in a statement without slowing clear chat turns."""
    text = unicodedata.normalize("NFKC", text).strip().casefold()
    if not text or text.endswith(("?", "!")) or closed_request(text):
        return False
    compact = re.sub(r"[\W_]", "", text)
    if not compact or _RESPONSE.fullmatch(compact):
        return False
    if re.search(r"请|帮我|给我|告诉我|介绍一下|^(?:为什么|什么|几[点个]|哪[里个儿种]|怎么|如何|"
                 r"可不可以|有没有|能不能|今天.{0,4}天气)|(?:吗|吧|呢|几点|多少|什么|如何|哪里|怎么样|"
                 r"ですか|ますか|나요|까요)$", compact):
        return False
    return not re.match(r"^(?:tell|show|check|say|give|help|open|close|what|where|how|will|can|could|"
                        r"when|did|is|do|are|please|why|would)\b", text)


class WordCosts:
    """Index the bundled dictionary by first character, without 350k str/float pairs."""
    def __init__(self, source):
        self._groups = {}
        for line in source:
            fields = line.split()
            if len(fields) < 2 or not fields[1].isdigit() or len(fields[0]) > 8:
                continue
            word, frequency = fields[:2]
            group = self._groups.get(word[0])
            if group is None:
                group = self._groups[word[0]] = bytearray()
            # Only two classes participate in the constrained 把 / 将 rule.
            # Storing a suffix here avoids a second dictionary of Python objects.
            tag = ""
            if len(word)==2 and len(fields)>2:
                tag = "N" if fields[2]=="n" else "V" if fields[2]=="vn" else ""
            group.extend(("\n" + word + " " + frequency + tag).encode("utf8"))

    def get(self, word, default=None, *, pos=False):
        if not word or len(word) > 8 or any(ch.isspace() for ch in word):
            return default
        group = self._groups.get(word[0])
        if not group:
            return default
        key = ("\n" + word + " ").encode("utf8")
        # Last entry wins, just as in the original dictionary.
        at = group.rfind(key)
        if at < 0:
            return default
        start = at + len(key)
        end = group.find(b"\n", start)
        if end < 0:
            end = len(group)
        tagged = group[end-1] in (78,86)
        if pos:
            return chr(group[end-1]) if tagged else default
        frequency = int(group[start:end-tagged])
        return log(60_000_000 / max(1, frequency))


@lru_cache(maxsize=1)
def word_costs():
    from .paths import TTS_HOME
    path = TTS_HOME / "kokoro-multi-lang-v1_1/dict/jieba.dict.utf8"
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as f:
        return WordCosts(f)


def word_cut(text, target):
    """Choose a nearby boundary on the most probable dictionary segmentation."""
    words = word_costs()
    s = text[:target + 9]
    costs = [0.] + [float("inf")] * len(s)
    prev = [0] * (len(s)+1)
    for i in range(1, len(s)+1):
        for j in range(max(0, i - 8), i):
            w = words.get(s[j:i], 17.9 if i-j == 1 else float("inf"))
            if costs[j] + w < costs[i]:
                costs[i], prev[i] = costs[j]+w, j
    i = len(s)
    while i > target:
        i = prev[i]
    return i or target


def _hide_blocks(text):
    text = re.sub(r"(?ms)^(?:[ \t]*)(?:```|~~~).*?(?:^(?:[ \t]*)(?:```|~~~)[^\n]*|\Z)", " ", text)
    return re.sub(r"(?s)<!--.*?(?:-->|\Z)|<think>.*?(?:</think>|\Z)", " ", text)


def clean(text: str) -> str:
    text = _hide_blocks(unicodedata.normalize("NFKC", text))
    text = re.sub(r"!?\[([^\]\n]*)\]\([^\n]*?\)", r"\1", text)
    text = re.sub(r"(?:[^]+|【[^】]*(?:†|来源)[^】]*】|\[\d+\])", " ", text)
    text = URL.sub(" ", text)
    text = re.sub(r"(?i)\b(?:[a-z]:[\\/]|\\\\)[^\s,，。！？;；]+", " ", text)
    text = re.sub(r"(?<![\w.])/(?:[\w.-]+/)+[^\s,，。！？;；]*", " ", text)
    text = re.sub(r"`([^`\n]*)`", lambda m: m[1] if re.fullmatch(r"[\w .+#-]{1,26}", m[1]) else " ", text)
    text = re.sub(r"(?m)^\s*(?:#{1,6}\s*|>\s*|[-*+]\s+|\d+[.)、]\s+)", "", text)
    text = re.sub(r"(?m)^\s*\|.*$|^\s*[-=|: ]{3,}$", " ", text)
    text = re.sub(r"[\U00010000-\U0010ffff\ufe0f\u200b-\u200f\u2600-\u27bf]", "", text)
    text = re.sub(r"(?:\*\*|__|~~|[`*#|<>])", "", text)
    text = re.sub(r"(?i)\b[a-z0-9_-]{28,}\b", "", text)
    text = re.sub(r"\s*\(\s*\)", "", text)
    text = re.sub(r"[ \t]+", " ", text).strip()
    text = re.sub(r"[ \t]+(?=[,。!?:;]|\.(?![0-9]))", "", text)
    return text


_MATH_RAW = re.compile(
    r"\\(?:[([]|(?:sqrt|frac|tfrac|dfrac|sum|prod|int|lim|begin|partial|mathbb|mathbf|left|right)(?![a-zA-Z]))"
    r"|\$\$|\$[^\s$][^$\n]{0,1024}(?<!\s)\$(?!\d)|[∫∑∏√∛∜∂∇∮∬∭]|[A-Za-z0-9)]\^\{?[-+A-Za-z0-9(]")
_MATH_BLOCK = re.compile(r"\\\[[\s\S]{0,12000}?\\\]|\$\$[\s\S]{0,12000}?\$\$")


def has_notation(text):
    return bool(_MATH_RAW.search(text))


def _readable_only(text, english):
    """Never infer algebra from punctuation. Keep the screen original and any spoken explanation."""
    if not has_notation(text):
        return text
    # Collapse display math before splitting so newlines inside an equation cannot leak into speech.
    text = _MATH_BLOCK.sub("√", _hide_blocks(text))
    utterances = []
    for part in BREAK.split(text):
        if not has_notation(part) and re.search(r"\w", part):
            utterances.append(part.strip())
    if utterances:
        return "\n".join(utterances)
    return "The formula is on screen." if english else "公式请看屏幕。"


def for_speech(text: str, *, full=False, english=False) -> str:
    text = _readable_only(text, english)
    text = clean(text)
    if not re.search(r"[\w\u3400-\u9fff]", text):
        return "The result is on screen." if english else "结果已显示在屏幕上。"
    limit = (620 if HAN.search(text) else 1700) if full else (72 if HAN.search(text) else 215)
    sentences = [s.strip() for s in BREAK.split(text) if re.search(r"\w", s)]
    chosen = []
    for s in sentences:
        if not full and len(chosen) >= 2:
            break
        if chosen and len(" ".join(chosen)) + len(s) + 1 > limit:
            break
        if len(s) > limit:
            cut = s[:limit]
            last = max(cut.rfind(x) for x in [",", "，", "、", ";", "；", " "])
            s = (cut[:last] if last > limit // 2 else cut).rstrip(" ,:，：、") + ("。" if HAN.search(s) else ".")
        if s and s[-1] not in ".!?。！？;；:":
            s += "。" if HAN.search(s) else "."
        chosen.append(s)
    return " ".join(chosen).strip() or ("See the screen." if english else "请看屏幕。")


def chunks(text: str, *, fast=True, converted=False, semantic=False, slow_conversion=False):
    """Prefer real phrase boundaries. Limit first GPU job without chopping up Latin words."""
    parts = []
    rest = text.strip()
    while rest:
        han = bool(HAN.search(rest[:20]))
        if semantic and han:
            # v2Pro predicts one acoustic token at a time on the CPU, even
            # with a GPU vocoder. A long first clause stalls first audio.
            # Keep the next clause short enough to cover it with this one.
            target = 5 if not parts else (7 if len(parts) == 1 else 8)
        elif slow_conversion and han and parts:
            # On CPU, both the bilingual reader and the voice converter must
            # finish before the previous audio runs out. Grow one word at a
            # time. Long Latin words and numbers remain indivisible below.
            target = 6 if len(parts) == 1 else 7
        elif parts:
            # Keep later chunks small enough to synthesize while a short
            # opening is playing. This also bounds temporary decoder buffers.
            # A short opening must cover synthesis of the next phrase. Bound
            # that one phrase more tightly on CPU, especially before acronyms.
            short_lead = not fast and len(parts) == 1 and len(re.sub(r"\W", "", parts[0])) <= 5
            target = (9 if short_lead else 14) if han else (32 if short_lead else 48)
        elif not fast:
            target = 6 if han else 24
        elif converted:
            target = 9 if han else 32
        else:
            target = 12 if han else 42
        minimum = 4 if han else 10
        # In "请用 Python 检查代码", the six letters in Python are two spoken
        # syllables. Keeping a short mixed phrase together avoids a prosody break
        # between its English name and the following Chinese word. Treat spelled
        # initialisms conservatively because every letter will be pronounced.
        cost = len(rest)
        if han and fast and not parts and len(rest) <= 22:
            for word in re.findall(r"[A-Za-z]+", rest):
                if len(word) >= 4 and not word.isupper() and " " not in pronounce(word):
                    cost -= len(word) - max(2, (len(word)+2)//3)
            cost -= min(rest.count(" "), 2)
        extra = (1 if slow_conversion else 2) if han else 6
        if cost <= target + extra:
            parts.append(rest)
            break
        # A comma immediately after a short clause is a better break than
        # separating the last two syllables from the rest of the clause.
        reach = target + (3 if han and fast and not parts and not semantic else 1)
        if semantic and parts:
            reach = target + 3
        cuts = [m.end() for m in re.finditer(r"[。！？?!,，、;；:：]|\.(?=\s|$)", rest[:reach])
                if m.end() >= minimum]
        if cuts:
            end = cuts[-1]
        else:
            # A very short lead-in can finish before the next conversion
            # does. Keep a few more syllables unless punctuation intervenes.
            floor = 6 if han and fast and converted and not semantic else minimum
            points = [m.end() for m in re.finditer(
                r"\s+|(?=[而但并因为然后如再把的时就所以到将请和还让需也已可在])", rest[:target+1])
                      if m.end() >= max(floor, target//2)]
            end = points[-1] if points else target
            if han:
                end = word_cut(rest, end)
                # Keep a subject with its verb, and avoid splitting a weekday.
                if end >= 5 and rest[end-1] in "我你他她" and rest[end:end+1] in ("都","也","会","要","能","将"):
                    end -= 1
                if end >= 4 and rest[end-1] in "上下" and rest[end:end+1] in ("午","次","载","班","来","去"):
                    end += 1
                if (semantic or slow_conversion) and parts and end >= 5 and end < len(rest):
                    if rest[end-2:end] in ("一个","这个","那个"):
                        if slow_conversion and end < 6 and word_cut(rest, end+2) > end:
                            end = word_cut(rest, end+2)
                        else:
                            end -= 2
                    elif slow_conversion and rest[end-1] in "从在把让跟将与和":
                        end -= 1
                period = re.match(r"[上下这]?(?:周|星期|礼拜)[一二三四五六日天]", rest[end-1:])
                if period:
                    end += len(period[0])-1
                if not parts and not fast and not semantic and end >= 4 and rest[end:].startswith(("把","将")):
                    # Prefer a complete short object over "我会" followed by
                    # a long second phrase or just the isolated preposition.
                    following = word_cut(rest, min(len(rest), end+3))
                    if following == end+3 and not re.search(r"[a-zA-Z]",rest[end:following]):
                        end = following
        # A lone sentence-final particle (for example 了 or 吗) has neither
        # enough phonetic context nor duration for the conversion models.
        # Keep the preceding word with it without cutting inside names or IDs.
        if (han and end < len(rest) and rest[end-1] not in "。！？?!,，、;；:："
                and re.fullmatch(r"[\u3400-\u9fff][。！？?!…]*", rest[end:])):
            earlier = word_cut(rest, end - 2) if end >= 6 else 0
            if (earlier >= 4 and re.fullmatch(r"[\u3400-\u9fff]+", rest[earlier-1:end])
                    and rest[earlier-1] not in "第从在把让跟将与和"):
                end = earlier
            else:
                end = len(rest)
        # Clock times, dates, decimal quantities and version numbers can
        # look like clause boundaries, including at the end of the window.
        for number in re.finditer(r"[+−-]?[$£€]?[0-9]+(?:,[0-9]{3})*(?:[:./-][0-9]+)*(?:[ \t]*%)?", rest):
            if number.start() < end < number.end():
                end = number.end()
                break
            if number.start() >= end:
                break
        while end < len(rest) and rest[end-1].isascii() and rest[end-1].isalnum() and rest[end].isascii() and rest[end].isalnum():
            end += 1
        piece = rest[:end].strip()
        if re.search(r"\w", piece):
            parts.append(piece)
        rest = rest[end:].lstrip()
    return parts
