"""Text intended for the listener, with bounded literal substitutions and per-sentence delivery."""
from __future__ import annotations

from dataclasses import dataclass, replace
import json
import re
from functools import lru_cache

from .speech_text import for_speech, speech_plan, HAN, has_notation

STYLES = {
    "auto": ("随语意变化", "Match the sentence"),
    "neutral": ("平实", "Neutral"),
    "warm": ("温和", "Warm"),
    "bright": ("轻快", "Upbeat"),
    "serious": ("严肃", "Serious"),
    "calm": ("舒缓", "Calm"),
    "question": ("好奇", "Curious"),
}
EFFECTS = {
    "custom": ("自定义", "Custom"),
    "deep": ("低沉", "Deep"),
    "bright": ("清亮", "Bright"),
    "tiny": ("小精灵", "Tiny"),
    "broadcast": ("电台播报", "Radio host"),
    "phone": ("老电话", "Telephone"),
    "robot": ("机器人", "Robot"),
    "echo": ("回声", "Echo"),
}
_MARK = re.compile(r"^\s*(?:\[\[|〔)(?:tone|语气)\s*[:=：]\s*(neutral|warm|bright|serious|calm|question|平实|温和|轻快|严肃|舒缓|好奇)(?:\]\]|〕)\s*", re.I)
_SENTENCE = re.compile(r"(?<=[。！？!?])(?=[^。！？!?])|(?<=\.)(?=\s|$)|[\r\n]+")
_END = re.compile(r"([。.!?！？…]+[’”」』]*)$")
_URGENT = re.compile(r"请注意|危险|警告|报错|异常|失败|谨慎|风险|不要|不可撤销|出错|不建议|警惕|"
                     r"\b(?:caution|warning|failed|error|danger|unsafe|urgent)\b", re.I)
_WARM = re.compile(r"抱歉|没关系|不用担心|别担心|别着急|难过|遗憾|辛苦|陪你|理解你|休息|慢慢来|谢谢|晚安|"
                   r"\b(?:sorry|understand|thank you|take care|good night|no worries)\b", re.I)
_BRIGHT = re.compile(r"太好|恭喜|好消息|真棒|成功|搞定|好呀|太棒|欢迎|[！!]|"
                     r"\b(?:great|congratulations|well done|awesome|wonderful)\b", re.I)
_QUESTION = re.compile(r"[？?]\s*$|[吗呢嘛么]([。.!！]*)$|^(怎么|为什么|哪[里个些]|谁|要不要|是否|能不能|可以吗)|"
                       r"^(?:who|what|when|where|why|how|do you|can you|would you)\b", re.I)
_PATH = re.compile(r"(?i)(?<![a-z0-9])(?:file:///)?[a-z]:[\\/](?![\\/])[^\r\n\]<>|*?\"，。！？；()]{1,420}?\.[a-z0-9]{1,10}(?=[^a-z0-9/\\.]|$)")
_MARKDOWN_PATH = re.compile(r"\[[^\n\]]{1,128}\]\(((?:file:///)?[a-zA-Z]:[/\\][^)\n]{1,512})\)")


_READ = re.compile(r"^\s*\[\[read=(.*?)\]\](?!\])\s*", re.I | re.S)
_INLINE = re.compile(r"^\s*\[\[v(?::(slow|quick))?\]\]\s*",re.I)
_END_INLINE = re.compile(r"(?:[。！？!?…]+|\.(?=\s|$)|[\r\n]+)\s*")


def _sequence(body,pace,partial):
    """Consecutive, explicitly headed sentences. Do not scan prose or code for markers."""
    from .phrasing import compact
    first,visible=compact(body,pace,partial)
    if not first:
        return None,visible
    offset=len(first.text)
    following=[]
    while len(following)<7:
        end=_END_INLINE.match(visible,offset)
        if not end:
            break
        tail=visible[end.end():]
        tone=_MARK.match(tail)
        text=tail[tone.end():] if tone else tail
        more=_INLINE.match(text)
        if not more:
            if partial and tone and not text.strip():
                visible=visible[:end.end()]
            elif partial and text.startswith("[") and any(
                    h.startswith(text) or (text.startswith(h) and "]]" not in text)
                    for h in ("[[v]]","[[v:","[[tone=")):
                visible=visible[:end.end()]
            break
        cue,words=compact(text[more.end():],(more[1] or "auto").lower(),partial)
        visible=visible[:end.end()]+words
        if not cue:
            break
        style=tone[1].casefold() if tone else ""
        style=next((code for code,names in STYLES.items() if style==names[0]),style)
        following.append((style,cue))
        offset=end.end()+len(cue.text)
    return (replace(first,following=tuple(following)) if following else first),visible


def _cues(text, partial=False):
    match = _MARK.match(text)
    style = match[1].casefold() if match else ""
    style = next((code for code, names in STYLES.items() if style == names[0]), style)
    body = text[match.end():] if match else text
    inline = _INLINE.match(body)
    if inline:
        hint, visible = _sequence(body[inline.end():], (inline[1] or "auto").lower(), partial)
        return style, hint, visible
    read = _READ.match(body)
    if read:
        return style, read[1], body[read.end():]
    if re.match(r"^\s*\[\[(?:read=|tone=|v:)",body,re.I) and "]]" not in body:
        # A cancelled turn may end halfway through an alternate spelling.
        return style, "", ""
    # Deltas may stop in the middle of a tag. Never submit a half cue to a
    # reader or show the same prefix twice while waiting for the first word.
    if partial:
        prefix = body.lstrip()[:340].casefold()
        if prefix.startswith(("[","〔")) and any(
                h.startswith(prefix) or (prefix.startswith(h) and "]]" not in prefix and "〕" not in prefix)
                for h in ("[[tone=", "[[read=", "[[语气=", "〔语气=", "[[v]]", "[[v:")):
            return style, "", ""
    return style, "", body


def style_tag(text, *, partial=False):
    style, _, body = _cues(text, partial)
    return style, body


def read_guide(answer, cfg):
    if not (cfg.phrase_flow or getattr(cfg,"_chat_cues",False)) or cfg.habits:
        return None
    _, payload, body = _cues(answer)
    if payload and not isinstance(payload,str):
        return payload
    if payload:
        from .phrasing import checked_hint
        return checked_hint(payload, _SENTENCE.split(body, maxsplit=1)[0])
    return None


def files_in(text):
    """Display-only local references. Never open or execute an agent-supplied path."""
    from urllib.parse import unquote
    paths = []
    for pattern in (_MARKDOWN_PATH, _PATH):
        for m in pattern.finditer(text):
            value = m[1] if m.lastindex else m[0]
            value = re.sub(r"(?i)^file:///", "", unquote(value)).strip()
            value = re.sub(r"(?:#L\d+(?:C\d+)?|:\d+(?::\d+)?)$", "", value)
            value = value.replace("/", "\\")
            if value not in paths and len(value) <= 520:
                paths.append(value)
    return paths[:12]


def _separate(left, right):
    if not left or not right:
        return left + right
    return left + (" " if left[-1].isascii() and right[0].isascii() else "") + right


def _tag_sentence(text, tag):
    match = _END.search(text)
    if match:
        prefix, ending = text[:match.start()].rstrip(), match[1]
    else:
        prefix, ending = text, ""
    if _END.search(tag):
        ending = ""
    return _separate(prefix, tag) + ending


@lru_cache(maxsize=12)
def _literal_pattern(keys):
    # Match the longest key once. No regex from preferences and no recursive expansion.
    return re.compile("|".join(re.escape(k) for k in sorted(keys, key=len, reverse=True)))


def personalize(text, cfg):
    if not cfg.habits:
        return text
    mapping = cfg.replacements
    if mapping:
        keys = tuple(k for k in mapping if k)[:80]
        if keys:
            text = _literal_pattern(keys).sub(lambda m: mapping[m.group()][:96], text)[:2500]
    if cfg.sentence_suffix.strip():
        tag = cfg.sentence_suffix.strip()
        text = " ".join(_tag_sentence(p.strip(), tag) for p in _SENTENCE.split(text) if p.strip())
    return _separate(_separate(cfg.prefix.strip(), text), cfg.suffix.strip()).strip()[:3000]


def structured_reply(text):
    """Recognize a whole JSON object or array. Treat its contents only as display text."""
    body = text.strip()
    if body.startswith("~~~") or body.startswith(chr(96)*3):
        lines = body.splitlines()
        if len(lines) > 2 and lines[0][3:].strip().casefold() in ("","json") and lines[-1].strip()==lines[0][:3]:
            body = "\n".join(lines[1:-1]).strip()
    if not body.startswith(("{","[")) or not body.endswith(("}","]")):
        return False
    if len(body) > 128_000:
        return True
    try:
        return isinstance(json.loads(body), (dict, list))
    except (ValueError, RecursionError):
        return False


def spoken_reply(answer, cfg):
    style, body = style_tag(answer)
    if structured_reply(body):
        text = "The structured reply is on screen." if cfg.en else "这次回复是结构化数据，原文在屏幕上。"
        return personalize(text, cfg), ""
    spoken = for_speech(body, full=cfg.full, english=cfg.en)
    if not cfg.casual and not cfg.full and files_in(body) and not re.search(
            r"文件位置|文件路径|见屏幕|显示在屏幕|on screen|file paths", spoken, re.I):
        spoken += " The file paths are on screen." if cfg.en else " 文件位置已列在屏幕上。"
    return personalize(spoken, cfg), style


@dataclass(frozen=True)
class Delivery:
    name: str = "neutral"
    rate: float = 1.
    pitch: float = 0.
    span: float = 1.
    end_pitch: float = 0.
    gain: float = 1.
    pause_ms: int = 0
    focus: tuple[int,int] | None = None
    boundary_ms: int = 0


PROSODY = {
    "neutral": Delivery(),
    "warm": Delivery("warm", .95, -.35, .96, -.55, .94, 90),
    "bright": Delivery("bright", 1.04, .65, 1.08, .3, 1.035, 45),
    "calm": Delivery("calm", .9, -.5, .89, -.6, .94, 130),
    "question": Delivery("question", .98, .2, 1.06, 1.5, 1., 70),
    "serious": Delivery("serious", .94, -.75, .93, -.9, 1.02, 110),
}


def delivery_for(text, cfg, tag=""):
    if not cfg.prosody:
        return PROSODY["neutral"]
    if cfg.tone in PROSODY:
        return PROSODY[cfg.tone]
    if tag in PROSODY:
        return PROSODY[tag]
    for pattern, key in ((_URGENT, "serious"), (_QUESTION, "question"), (_WARM, "warm"), (_BRIGHT, "bright")):
        if pattern.search(text):
            return PROSODY[key]
    return PROSODY["neutral"]


def phrases(text, cfg, hint="", fast=True, tag="", *, guide=None):
    """Do not infer prosody separately from each small TTS chunk of one sentence."""
    protocols = {}
    following = iter(guide.following if guide else ())
    for sentence in _SENTENCE.split(text):
        sentence = sentence.strip()
        if not re.search(r"\w", sentence):
            continue
        pieces = speech_plan(sentence, cfg.voice, hint=hint, fast=fast, cross=cfg.cross_language,
                             preferred=cfg.reading_language)
        protocol = None
        connected = cfg.phrase_flow or bool(guide and getattr(cfg,"_chat_cues",False))
        if (connected or tag) and pieces and pieces[0][2] in ("zh","en"):
            from .phrasing import group_mandarin, group_english, voice_protocol
            voice = pieces[0][1]
            if voice not in protocols:
                protocols[voice] = voice_protocol(voice)
            protocol = protocols[voice]
            if pieces[0][2]=="zh" and "tone" not in protocol.features:
                tag = ""
        delivery = delivery_for(sentence, cfg, tag)
        if connected and protocol and "groups" in protocol.features:
            if guide and (guide.text != sentence.rstrip("。？！?!….") or guide.lang != pieces[0][2]):
                guide = None
                following = iter(())
            if guide and guide.lang=="en":
                pieces = group_english(sentence,pieces,guide)
            else:
                pieces = group_mandarin(sentence, pieces, guide, max_han=protocol.max_han)
        else:
            guide = None
        offset = 0
        for i, (part, voice, lang) in enumerate(pieces):
            current = delivery
            if guide and lang=="en":
                while offset<len(sentence) and sentence[offset]==" ":
                    offset += 1
                if not sentence.startswith(part, offset):
                    guide = None
            if (connected and cfg.prosody and cfg.tone == "auto" and lang in ("zh","en")
                    and protocol and "focus" in protocol.features and guide and guide.focus
                    and not voice.startswith(("google:", "volc:"))
                    and offset <= guide.focus[0] < guide.focus[1] <= offset + len(part)):
                if (protocol.aligned and lang=="zh") or voice.startswith(("bvp:","kokoro:")):
                    current = replace(delivery, focus=(guide.focus[0]-offset,guide.focus[1]-offset))
                else:
                    # Voices without alignment can only emphasize the containing phrase.
                    current = replace(delivery, name="focus" if delivery.name == "neutral" else delivery.name,
                                      rate=delivery.rate*(protocol.focus_rate/1000),
                                      gain=delivery.gain*(protocol.focus_gain/1000))
            if guide and not voice.startswith(("volc:", "google:")):
                if guide.pace!="auto" and cfg.prosody and cfg.tone=="auto":
                    current = replace(current, rate=current.rate*(.92 if guide.pace=="slow" else 1.07))
                if offset+len(part) in guide.pauses and i!=len(pieces)-1:
                    current = replace(current,boundary_ms=145)
            yield part, voice, lang, current, i == len(pieces)-1
            offset += len(part)
        tag,guide = next(following,("",None))


def complete_opening(delta):
    """Return one complete sentence for a tentative, local work-mode render."""
    _, text = style_tag(delta[:320], partial=True)
    match = re.match(r"[^。！？!?\n]+?(?:[。！？!?]|\.(?=\s|$))", text.strip())
    if not match:
        return ""
    sentence = match.group()
    if has_notation(sentence):
        return ""
    if (re.search(r"[#<>{}\[\]|\x60~\\/=]|(?:https?|www)[.:]|\w:[\\/]", sentence, re.I)
            or not re.search(r"\w", sentence) or sentence.lstrip().startswith((">", "•", "-"))):
        return ""
    return sentence


def early_phrase(delta):
    """Return only a stable spoken clause of a verified final-answer stream."""
    _, content = style_tag(delta, partial=True)
    if has_notation(content) or "$" in content:
        return ""
    # Short, self-contained answers such as "北京。" and "Yes!" need no
    # trailing clause. Keep numbers, initials and partial directives out.
    if re.fullmatch(r"(?:[\u3400-\u9fff]{1,2}[。！？!?]|[A-Za-z]{2,8}[!?])", content.strip()):
        return content.strip()
    if len(content) < 3 or re.search(r"[#<>{}\[\]|\x60*~\\/=]|(?:https?|www)[.:]|[a-z]:", content, re.I):
        return ""
    # The tail of an incomplete style directive or a Markdown link cannot be spoken.
    if content.lstrip().startswith(("〔", "（", "(", ">", "•", "-", "1.")):
        return ""
    for m in re.finditer(r"[,，。！？?!；;…]|\.(?=\s|$)", content):
        piece = content[:m.end()].strip()
        if piece[-1] == "." and len(piece) > 1 and piece[-2].isdigit():
            continue
        if len(piece) >= (4 if HAN.search(piece) else 10):
            return piece
    return ""
