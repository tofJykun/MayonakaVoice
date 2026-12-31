"""Local addressee detection. No background utterance is sent to a model or written to disk."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import os
from pathlib import Path
import re
import sys
import unicodedata
from .identity import ZH, EN, NICKNAME

# Prefixes are deliberately bounded. A name mentioned later in a statement is not a call.
_GREETING = re.compile(
    r"(?:(?:那个|嗯+|呃+|喂|嗨|哎|诶|欸|嘿|哈喽|哈啰|你好呀?|您好|早上好|晚上好|在吗|"
    r"请问(?:一下)?|麻烦(?:一下)?|请|呼叫|帮个忙|打扰一下|对了|等等|"
    r"hey(?=\W|[一-龥])|hello(?=\W|[一-龥])|hi(?=\W|[一-龥])|ok(?:ay)?(?=\W|[一-龥])|"
    r"excuse me(?=\W)|すみません|ねえ|저기요|안녕)[\s,，:：。.!！?？、~～]*)", re.I)
_SEP = re.compile(r"[\s,，:：。.!！?？、~～…—-]*")
_CANCEL = re.compile(
    r"^(?:(?:不用|不要|别|不必)(?:再)?(?:回答|回复|说话|理我|管了|理会|听了)|算了吧?|没事了?|取消|停(?:止|一下)?|"
    r"我没叫你|不是叫你|不是在叫你|别出声|不叫你|never mind|nevermind|cancel|stop|don't answer)[哦啊呀吧啦了。.!！?？,，\s]*$", re.I)
_REFERENCE = re.compile(
    r"^(?:爷|妈|婆|姐|哥|叔|师|板|的|们|这个(?:人|词|名字)|这(?:个|俩|两|三)字|(?:他|她)(?:的|说|是|在|有)|"
    r"叫做|说过|说了|表示|告诉我他|刚才说|也(?:正|在|是|说|有)|正在|是谁|是个|是我|是他|是她|是什么(?:意思|人)|在哪里上班|"
    r"is\b|was\b|has\b|said\b|means\b|['’]s\b)", re.I)
_REQUEST = re.compile(
    r"^(?:请|帮|麻烦|算|告诉|介绍|查|写|能|给|回答|解释|读|说|听|翻译|你好|你|我想|打开|创建|继续|"
    r"为什么|谁|怎么|几点|今天|明天|现在|在吗|可以|这|有|要|把|换|播放|推荐|再|帮忙|做|来|"
    r"what|why|where|who|how|can|could|would|please|tell|give|read|help|write|play|show|open|set|do|go)", re.I)
_DIRECT = re.compile(
    r"^(?:检查|分析|整理|优化|总结|比较|解释|计算|推导|复述|重复|讲|猜|看|搜|读|念|找|"
    r"改|调整|修改|关闭|切换|保存|记|提醒|播放|暂停|启动|运行|执行|测试|设置|安排|取消|"
    r"多少|几|哪|什么|是否|接下来|好久不见|早安|晚安)|"
    r"(?:[?？]|[吗呢么][。！!]?)$|(?:一下|提醒我|帮我|告诉我|给我|可不可以|好不好|行不行)")
_HAN = re.compile(r"[\u3400-\u9fff]+")
_SPACED = re.compile(r"[\s·•_-]+")
_MAYONAKA = (ZH, NICKNAME, EN.casefold(), "xiaoye", "まよなか", "マヨナカ", "마요나카")
_COMMON_HEARINGS = {"小叶", "晓叶", "小烨", "小野"}
MATCH_MODES = ("exact", "balanced", "phonetic", "relaxed")
DEFAULT_MATCH = "phonetic"
_FOOD = re.compile(
    r"^(?:很|真|好|太|最|挺|不|也|还|真是|特别|有点|非常|看起来|闻起来|吃起来){0,4}(?:好吃|难吃|好喝|香|美味|贵|便宜|丰盛|"
    r"吃(?:啥|什么|点|了|完|不|太|多|得|吗|呢)|是(?:什么|啥|指)|要吃|想吃|怎么做|做好了|到了|送到了|都凉了|店|摊|外卖)")
_INDIRECT = re.compile(r"^(?:说得对|说的|说要|叫我|让[我他她]|跟[我他她]|和[我他她]|去上班|来过|刚刚说|是我的|今天没来)")
# Do not split these common words between a sound-alike and its supposed request.
_CROSSING = frozenset(("也许", "业务", "业余", "叶子", "野外", "野生", "爷爷", "页面"))
_EN_HEARING = re.compile(r"^ma(?:y[ou]|i[ou]|h?yo)(?:n+|kn+)(?:a|o)(?:ck|k|c)(?:a|ah)$", re.I)
_EN_CALL = re.compile(
    r"^(ma(?:y[aeiou]|i[ou]|u)(?:k?n{1,2})[aeiou](?:ck?|k)(?:[lr]?[aeiou]h?))"
    r"(?=[\s,，:!?….-]+(?:what|when|where|who|how|could|will|can|would|please|tell|read|show|help|are)\b)",
    re.I)
_SPLIT_CALL = re.compile(
    r"^(?:(?P<greeting>hey|hello|hi|ok(?:ay)?)\b[\s,!.]+)?"
    r"(?P<name>[a-z]+(?:\s+[a-z]+)?)[\s,!.-]+"
    r"(?P<request>(?:can|could|would|will|do|are)\s+you\b.+|please\s+.+|"
    r"(?:what|when|where|how|why|who)\s+.+)$", re.I)
_DEFAULT_ALIASES = {
    **{name: _MAYONAKA for name in _MAYONAKA},
    "牢大": ("老大", "劳大", "老打", "老达", "牢达", "loda", "laoda", "loadow"),
}


@lru_cache(maxsize=1)
def _pinyin():
    from .paths import ASR_HOME
    folder = ASR_HOME / "wake"
    if str(folder) not in sys.path:
        sys.path.append(str(folder))
    try:
        from pypinyin import lazy_pinyin, Style
        return lambda text: tuple(lazy_pinyin(text, style=Style.NORMAL, errors="default"))
    except ImportError:
        return None


@lru_cache(maxsize=128)
def _sounds(text):
    fn = _pinyin()
    return fn(text) if fn else ()


@lru_cache(maxsize=256)
def _readings(char):
    """Alternative readings of one recognized character, with no phrase combinations."""
    if not _pinyin():
        return ()
    from pypinyin import pinyin, Style
    result = pinyin(char, style=Style.NORMAL, heteronym=True, errors="ignore")
    return tuple(result[0]) if result else ()


def _same_syllables(name, head, *, relaxed):
    expected = _sounds(name)
    if not expected or len(expected) != len(name) or not all(s.isascii() and s.isalpha() for s in expected):
        return False
    if expected == _sounds(head):
        return True
    return relaxed and all(s in _readings(c) for s, c in zip(expected, head, strict=True))


def clean_name(text):
    return _SPACED.sub("", unicodedata.normalize("NFKC", text).casefold().strip())[:32]


def name_choices(name, alternatives="", mode=DEFAULT_MATCH):
    names = [clean_name(k) for k in [name, *re.split(r"[,，;；\n、|]", alternatives)[:12]]]
    names = [n for n in names if n and re.search(r"\w", n)]
    if not names:
        names = [ZH]
    if mode != "exact":
        names += list(_DEFAULT_ALIASES.get(names[0], ()))
    return tuple(sorted(dict.fromkeys(names), key=len, reverse=True))


@dataclass(frozen=True)
class Decision:
    state: str
    text: str = ""
    match: str = ""


def _find_name(text, names, greeted, mode=DEFAULT_MATCH):
    """Return a source offset, respecting spaces and preserving the original message."""
    norm = ""
    mapping = []
    for i, character in enumerate(text[:70]):
        if _SPACED.fullmatch(character):
            continue
        if not character.isalnum():
            break
        unit = unicodedata.normalize("NFKC", character).casefold()
        norm += unit
        mapping.extend([i+1] * len(unit))
    for exact in ((True,) if mode == "exact" else (True, False)):
        for name in names:
            n = len(name)
            # Unfamiliar names can shift vowels or acquire a liquid consonant.
            # Only accept that looser syllable pattern between a greeting
            # and an explicit request. Never scan for it inside a sentence.
            if not exact and greeted and name == EN.casefold():
                match = _EN_CALL.match(text)
                if match:
                    return match.end(), "homophone"
            if not n or len(norm) < n:
                continue
            head = norm[:n]
            end = mapping[n-1]
            if exact:
                if head != name:
                    continue
                if name[-1].isascii() and text[end:end+1].isascii() and text[end:end+1].isalnum():
                    continue
                return end, "name"
            if name == EN.casefold():
                # A name outside an English ASR vocabulary often becomes two
                # common words. Require a whole vocative, never an arbitrary prefix.
                for length in range(7, min(len(norm),14)+1):
                    stop = mapping[length-1]
                    if not _EN_HEARING.fullmatch(norm[:length]):
                        continue
                    tail = text[stop:]
                    gap = _SEP.match(tail).end()
                    if not tail or gap and (greeted or not tail[gap:] or _REQUEST.match(tail[gap:])):
                        return stop, "homophone"
            if not (2 <= n <= 32 and _HAN.fullmatch(name) and _HAN.fullmatch(head)):
                continue
            rest = text[end:]
            if mode == "balanced" and not (
                    greeted or _SEP.match(rest).end() or _REQUEST.match(rest) or _CANCEL.fullmatch(rest)
                    or not rest and head in _COMMON_HEARINGS and name in _MAYONAKA):
                continue
            if _same_syllables(name, head, relaxed=mode == "relaxed"):
                return end, "homophone"
    if mode == "relaxed" and norm and _HAN.fullmatch(norm):
        # ASR may insert a comma between syllables. Only join an interrupted
        # name at the initial position. Never skip words or cross a sentence.
        tail = text[mapping[-1]:]
        gap = re.match(r"\s*[，,、]\s*([\u3400-\u9fff]+)", tail)
        if gap:
            for name in names:
                n = len(name)
                if not (len(norm) < n <= 32 and _HAN.fullmatch(name)):
                    continue
                head = norm + gap[1][:n-len(norm)]
                if len(head) == n and (head == name or _same_syllables(name, head, relaxed=True)):
                    return mapping[-1] + gap.start(1) + n-len(norm), "split"
    return 0, ""


def address(text, names, mode=DEFAULT_MATCH):
    text = text.strip()
    if not text or text.startswith(("「", "『", "“", '"', "‘", "'")):
        return Decision("ignore")
    offset = _SEP.match(text).end()
    for n in range(5):
        end, match = _find_name(text[offset:], names, n > 0, mode)
        if end:
            break
        greeting = _GREETING.match(text, offset)
        if not greeting:
            return Decision("ignore")
        offset = greeting.end()
    else:
        return Decision("ignore")
    raw = text[offset+end:]
    skip = _SEP.match(raw).end()
    rest = raw[skip:].strip()
    if not skip and _REFERENCE.match(rest):
        return Decision("ignore")
    if not n and not skip:
        heard_name = clean_name(text[offset:offset+end])
        if (heard_name == "小夜" and rest.startswith("曲")
                or match != "name" and heard_name[-1:] + rest[:1] in _CROSSING
                or _INDIRECT.match(rest)
                or match != "name" and heard_name in ("宵夜","消夜") and _FOOD.match(rest)):
            return Decision("ignore")
    if rest and re.search(r"^(?:is\b|was\b|said\b|means\b|has\b)", rest, re.I) and raw[:1].isspace():
        return Decision("ignore")
    # Repeated greetings and repeated names are common in noisy audio.
    for _ in range(2):
        repeated, _ = _find_name(rest, names, True, mode)
        if not repeated:
            break
        rest = rest[repeated:]
        rest = rest[_SEP.match(rest).end():]
    if _CANCEL.fullmatch(rest):
        return Decision("cancel")
    if not rest or re.fullmatch(r"(?:呀|啊|哎|哦|诶|喂|嗯+|小助手|听我说|在不在)[。!?？！，, ]*", rest):
        return Decision("armed", match=match)
    if match == "homophone" and not (n or _REQUEST.match(rest)):
        # A complete homophone on its own or separated from the request is a
        # call. With no break, avoid taking the start of a statement as a name.
        if (mode == "balanced" or not _HAN.search(text[offset:offset+end])
                or mode == "phonetic" and not (skip or _DIRECT.search(rest))):
            return Decision("ignore")
    return Decision("send", rest, match)


def _agree_on_call(primary, alternate):
    """A clipped vocative needs a second decoder and an identical addressed request."""
    first = _SPLIT_CALL.fullmatch(primary.strip())
    second = _SPLIT_CALL.fullmatch(alternate.strip())
    if not (first and second):
        return ""
    a, b = clean_name(first["name"]), clean_name(second["name"])
    if a == b or bool(first["greeting"]) != bool(second["greeting"]):
        return ""
    # A clipped name needs a greeting and an independently heard longer
    # variant. Without a greeting require two distinct, near-complete names.
    clipped = (first["greeting"] and re.fullmatch(r"ma[ck][ao]", a)
               and re.fullmatch(r"m(?:a?[yi]o)(?:[ao]ka|k?n[ao](?:ck?|k)a?)", b))
    def near(name):
        return re.fullmatch(r"m(?:ay[ou]|yo|ao|io)(?:n|k)[ao](?:ck?|k)a", name)
    if not clipped and not (near(a) and near(b) and "n" in a+b):
        return ""
    words = lambda s: re.findall(r"[a-z0-9]+", s.casefold())
    return first["request"] if words(first["request"]) == words(second["request"]) else ""


class WakeGate:
    """A direct address can be split over two VAD turns. Retain only the expiry time."""
    @classmethod
    def from_settings(cls, cfg):
        return cls(cfg.wake_name, cfg.wake_aliases, cfg.wake_seconds, cfg.wake_match)

    def __init__(self, name, aliases="", timeout=5., mode=DEFAULT_MATCH):
        self.mode = mode if mode in MATCH_MODES else DEFAULT_MATCH
        self.names = name_choices(name, aliases, self.mode)
        self.primary = clean_name(name)
        self.timeout = max(1., min(12., timeout))
        self.deadline = 0.

    def keep_listening(self, text):
        from .speech_text import incomplete_opening
        decision = address(text, self.names, self.mode)
        return decision.state == "armed" or (decision.state == "send" and incomplete_opening(decision.text))

    def check(self, text, start, end, alternate=""):
        armed = bool(self.deadline and start <= self.deadline)
        self.deadline = 0.
        decision = address(text, self.names, self.mode)
        if text.strip().startswith(("「", "『", "“", '"', "‘", "'")):
            return Decision("ignore")
        if decision.state == "ignore" and not armed and alternate and self.mode != "exact":
            # Two already-running ASR models often disagree on a short name.
            # An alternative must be a complete vocative plus a request, or a short call.
            other = address(alternate, self.names, self.mode)
            if (other.state == "send" and _REQUEST.match(other.text)
                    and len(text) <= 2 * len(alternate) + 4
                    and not _find_name(text, self.names, False, self.mode)[0]):
                decision = other
            elif (other.state == "armed" and len(text) <= 8
                  and not _find_name(text, self.names, False, self.mode)[0]):
                decision = other
            elif self.primary in _MAYONAKA and (request := _agree_on_call(text, alternate)):
                decision = Decision("send", request, "agreement")
        if decision.state == "ignore" and not armed and self.mode != "exact":
            if self.primary in _MAYONAKA:
                for hypothesis in (text, alternate):
                    # ASR may join the interjection 嘿 and 小夜 into a proper noun.
                    heard = re.fullmatch(r"黑(?:小叶|晓叶|小夜|晓夜)[,，\s]*((?:请|帮我|能不能|麻烦你).+)", hypothesis)
                    if heard:
                        decision = Decision("send", heard[1], "salutation")
                        break
            if self.primary == "牢大":
                for hypothesis in (text, alternate):
                    heard = re.fullmatch(r"黑老大[,，\s]*((?:请|帮我|能不能|麻烦你).+)", hypothesis)
                    if heard:
                        decision = Decision("send", heard[1], "salutation")
                        break
        if decision.state == "armed":
            self.deadline = end + self.timeout
        elif decision.state == "ignore" and armed and text.strip():
            if _CANCEL.fullmatch(text.strip()):
                return Decision("cancel")
            # Do not treat a third-person mention or a quoted command as the follow-up.
            if text.strip().startswith(("「", "“", '"', "『")) or _find_name(text, self.names, False, self.mode)[0]:
                return Decision("ignore")
            return Decision("send", text.strip(), "followup")
        return decision
