"""Bounded Mandarin and English cues, anchored to positions in visible text."""
from __future__ import annotations

from dataclasses import dataclass
import re

from .speech_text import word_costs


@dataclass(frozen=True)
class SpeechProtocol:
    features: frozenset[str] = frozenset(("tone", "groups", "focus"))
    max_han: int = 12
    focus_rate: int = 975
    focus_gain: int = 1060
    aligned: bool = False


_COMPATIBLE = SpeechProtocol()
ALIGNMENT = {"version":1, "output":"phone_attention", "hop":640, "unit":"phone", "head":0}


def speech_protocol(meta):
    """Decode inert VOMA Speech 1 data. No instructions, URLs or executable hooks."""
    aligned = "speech_alignment" in meta
    if aligned:
        spec = meta["speech_alignment"]
        if (type(spec) is not dict or spec != ALIGNMENT
                or any(type(spec[k]) is not type(v) for k,v in ALIGNMENT.items())
                or meta.get("kind") != "gsv" or "speech_protocol" not in meta):
            raise ValueError("Invalid .voma speech alignment")
    if "speech_protocol" not in meta:
        return _COMPATIBLE
    obj = meta["speech_protocol"]
    bounds = {"max_han": (8, 16), "focus_rate": (930, 1000), "focus_gain": (1000, 1120)}
    if (type(obj) is not dict or set(obj) - {"version", "languages", "features", *bounds}
            or type(obj.get("version")) is not int or obj["version"] != 1
            or obj.get("languages") != ["zh"]):
        raise ValueError("Unsupported .voma speech protocol")
    features = obj.get("features")
    if (type(features) is not list or not 1 <= len(features) <= 3
            or any(type(f) is not str or f not in _COMPATIBLE.features for f in features)
            or len(set(features)) != len(features)
            or ("focus" in features and "groups" not in features)
            or (aligned and "focus" not in features)):
        raise ValueError("Invalid .voma speech features")
    values = {}
    for key, (lo, hi) in bounds.items():
        value = obj.get(key, getattr(_COMPATIBLE, key))
        if type(value) is not int or not lo <= value <= hi:
            raise ValueError("Invalid .voma speech limit: " + key)
        values[key] = value
    return SpeechProtocol(frozenset(features), **values, aligned=aligned)


def voice_protocol(voice):
    from .paths import TTS_HOME
    from .voicepack import get
    pack = get(TTS_HOME, voice)
    return speech_protocol(pack.meta) if pack else _COMPATIBLE


_CLAUSE = re.compile(r"([\u3400-\u9fff]+)([，,、。？！?!；;：:…]*)")
_SHORT_GROUPS = re.compile(
    r"(?P<repeat>[\u3400-\u9fff])一(?P=repeat)|[那这哪]一?(?:句话|件事|道题|个字|个问题|本书|种[方做看说想解用]法)"
    r"|(?:星期|礼拜)[一二三四五六日天]|[上中下]午|[今明昨]天|值得|解法|[连想站听看读加合]起来")
_END = "的地和与把将从在向给比为让就要很更也正还都没不想请能太最是"
_START = "的了着过吧吗呢啊呀得"
_PHRASE = re.compile(r"(?:但是|然后|如果|所以|因此|其实|因为|不过|可以|应该|值得|需要|以及|而且|还是|同时|已经)")


@dataclass(frozen=True)
class ReadHint:
    text: str
    breaks: tuple[int, ...]
    focus: tuple[int, int] | None
    pauses: tuple[int, ...] = ()
    joined: tuple[int, ...] = ()
    pace: str = "auto"
    lang: str = "zh"
    following: tuple[tuple[str, ReadHint], ...] = ()


_END_MARK = re.compile(r"[。！？!?…]+|\.(?=\s|$)|[\r\n]")
_HAN_WORD = re.compile(r"[\u3400-\u9fff]+")
_ENGLISH = re.compile(r"[A-Za-z]+(?:[ '’\-][A-Za-z]+)*")


def compact(body, pace="auto", partial=False):
    """Parse one explicitly marked sentence. All words are visible in the reply.

    Do not guess alternate words. Unrecognized syntax never becomes a hidden
    spoken string. Each additional sentence needs its own explicit header.
    """
    stop = _END_MARK.search(body,0,193)
    if not stop and partial and len(body)<193:
        return None, ""
    raw = body[:stop.start()] if stop else body
    if not raw or len(raw)>192 or pace not in ("auto","slow","quick"):
        return None, body
    cue = _parse(raw, pace, compact=True)
    if cue is not None:
        return cue, cue.text + body[len(raw):]
    if re.fullmatch(r"[\u3400-\u9fffA-Za-z '’|*~-]+",raw):
        return None, re.sub(r"[|*~]","",raw)+body[len(raw):]
    return None, body


def _parse(payload, pace, *, compact):
    if not payload or len(payload) > (192 if compact else 80):
        return None
    plain, breaks, pauses, joined = "", [], [], []
    focus = opening = None
    previous = ""
    script = "en" if compact and re.search("[A-Za-z]", payload) else "zh"
    tokens = re.findall(r"\|\||[|*~]|[^|*~]+",payload)
    last = 0
    for token in tokens:
        if token == "*":
            if focus is not None:
                return None
            if opening is None:
                opening = len(plain)
            else:
                word = plain[opening:]
                if not word or word != word.strip():
                    return None
                focus, opening = (opening,len(plain)), None
        elif token in ("|","||","~"):
            if (not compact and token!="|" or opening is not None or not plain or last==len(plain)
                    or previous in ("|","||","~") or plain[-1].isspace()):
                return None
            if script=="zh" and len(plain)-last>32:
                return None
            (breaks if token=="|" else pauses if token=="||" else joined).append(len(plain))
            last = len(plain)
        else:
            plain += token
        previous = token
    if opening is not None or last==len(plain) or len(breaks)+len(pauses)+len(joined)>9 or len(pauses)>2:
        return None
    if script=="zh":
        if not _HAN_WORD.fullmatch(plain) or len(plain)>40 or len(plain)-last>32:
            return None
    else:
        if len(plain)>148 or not _ENGLISH.fullmatch(plain) or len(plain.split())>24:
            return None
        if any(plain[i]!=" " for i in (*breaks,*pauses,*joined)):
            return None
        if focus and ((focus[0] and plain[focus[0]-1]!=" ") or
                      (focus[1]<len(plain) and plain[focus[1]]!=" ")):
            return None
    return ReadHint(plain, tuple(breaks), focus, tuple(pauses), tuple(joined), pace, script)


def checked_hint(payload, body):
    """Reject partial, repeated or substituted text. Never render the markup itself."""
    hint = _parse(payload, "auto", compact=False)
    return hint if hint and hint.text == body.strip().rstrip("。？！?!….") else None


_RESULT = re.compile(r"[弄搞想讲看画说问听查分写读找算学记做拿放认走](?:清楚|明白|完整|准确|[起出下上进回过][来去])")
_ATTRIBUTE = frozenset("的份套项批本组门篇部类张个种次台架件条款幅座支")
_TIME_REPRISE = re.compile(
    r"(?P<t>[今明昨后前]天|[今明去]年|上午|下午|晚上|周[一二三四五六日天])的"
    r"[\u3400-\u9fff]{1,3}?(?P=t)[\u3400-\u9fff]{2,5}$")


def _object_bonds(text, words, valid):
    """Conservative plain-text fallback. Never generalise to every noun pair."""
    from .speech_text import WordCosts
    points = [0, *sorted(valid)]
    anchor = -100
    for i, j, k in zip(points, points[1:], points[2:]):
        if j-i == 1 and text[i] in "把将":
            anchor = j
        if j-i == 1 and k-j == 2 and _RESULT.fullmatch(text[i:k]):
            yield j
        elif (0 < i-anchor <= 6 and j-i == k-j == 2 and text[i-1] in _ATTRIBUTE
              and isinstance(words, WordCosts) and words.get(text[i:j],pos=True) == "V"
              and words.get(text[j:k],pos=True) == "N"):
            yield j


def _boundaries(text, *, plain=False):
    """Use the existing shared dictionary. No model, reload or long-lived text cache."""
    words = word_costs()
    costs = [0.] + [float("inf")] * len(text)
    prev = [0] * (len(text) + 1)
    for i in range(1, len(text) + 1):
        for j in range(max(0, i-8), i):
            score = costs[j] + words.get(text[j:i], 17.9 if i-j == 1 else float("inf"))
            if score < costs[i]:
                costs[i], prev[i] = score, j
    valid = set()
    i = len(text)
    while i:
        valid.add(i)
        i = prev[i]
    for m in _SHORT_GROUPS.finditer(text):
        valid.difference_update(range(m.start()+1, m.end()))
    if plain:
        valid.difference_update(_object_bonds(text, words, valid))
    return valid


def _cuts(text, proposed, *, semantic, max_han=12, protected=(), force=()):
    n = len(text)
    if semantic and not force and 8<=n<=max_han:
        # Some autoregressive readers restart at the repeated time adjunct.
        # Preserve an explicit join or focus and avoid splitting pronouns.
        match = _TIME_REPRISE.fullmatch(text)
        if match:
            edge = text.find(match["t"],3)
            if 4<=edge<=n-4 and edge not in protected and edge in _boundaries(text):
                return [edge,n]
    if n <= max_han and not force:
        return [n]
    choices = _boundaries(text,plain=not (proposed or protected or force)).difference(protected)
    # Forced boundaries must be plausible word edges. A directive is never
    # permission to split a word. Avoid isolated single-syllable fragments.
    points = [0, *force, n]
    if force and (not choices.issuperset(force) or any(b-a<3 for a,b in zip(points,points[1:]))):
        force = ()
        if n <= max_han:
            return [n]
    goal = 8 if semantic else 11
    cap = max_han if semantic else max_han + 4
    # Pick the least costly complete sequence, so a locally ideal first cut
    # cannot strand a single character at the end of the next chunk.
    path = {0: (0., [])}
    for end in sorted(choices):
        mark = 0.
        if end < n:
            mark += 9. if text[end-1] in _END or text[end] in _START else 0.
            mark -= 4. if _PHRASE.match(text, end) else 0.
            mark -= 9. if end in proposed else 0.
        for start in range(max(0,end-cap),end):
            if start not in path or any(start < boundary < end for boundary in force):
                continue
            width = end-start
            cost, prefix = path[start]
            target = 6 if semantic and not start else goal
            score = cost + 6 + .35*(width-target)**2 + mark
            if width < 4:
                score += (4-width)*30
            if end not in path or score < path[end][0]:
                path[end] = score, prefix+[end]
    return path.get(n,(0,[]))[1]


def group_mandarin(sentence, pieces, hint=None, *, max_han=12):
    """Repartition ordinary Han clauses only, without inserting or dropping characters."""
    if not pieces or len(sentence) > 120:
        return pieces
    _, voice, lang = pieces[0]
    if (lang != "zh" or voice.startswith(("google:", "volc:"))
            or any((v,l) != (voice,lang) for _,v,l in pieces)
            or "".join(part for part,_,_ in pieces) != sentence):
        return pieces
    if len(pieces) == 1 and not (hint and hint.pauses) and len(sentence.rstrip("，,、。？！?!；;：:…")) <= max_han:
        return pieces
    result = []
    pos = 0
    while pos < len(sentence):
        match = _CLAUSE.match(sentence, pos)
        if not match:
            return pieces  # Mixed script, spaces, numerals, quoted strings or unusual punctuation.
        clause, punctuation = match.groups()
        # Respect commas that are already present. Never turn each proposed group into a TTS call.
        cue = hint if hint and clause == hint.text else None
        protected = set(cue.joined if cue else ())
        if cue and cue.focus:
            protected.update(range(cue.focus[0]+1, cue.focus[1]))
        ends = _cuts(clause, cue.breaks if cue else (), semantic=voice.startswith("gsv:"),
                     max_han=max_han, protected=protected, force=cue.pauses if cue else ())
        if not ends:
            return pieces
        start = 0
        for end in ends:
            part = clause[start:end] + (punctuation if end == len(clause) else "")
            if result and len(part.rstrip("，,、。？！?!；;：:…")) < 3 and len(result[-1][0])+len(part) <= max_han+1:
                result[-1] = (result[-1][0]+part,voice,lang)
            else:
                result.append((part,voice,lang))
            start = end
        pos = match.end()
    if (len(result) > 1 and not (hint and len(result[0][0]) in hint.pauses)
            and len(result[0][0].rstrip("，,、。？！?!；;：:…")) < 4
            and len(result[0][0]) + len(result[1][0]) <= max_han+5):
        result[:2] = [(result[0][0]+result[1][0], voice, lang)]
    return result if "".join(p[0] for p in result) == sentence else pieces


def group_english(sentence, pieces, hint):
    """Keep words and original spaces intact. Do not isolate a single accent word."""
    if (not pieces or hint.lang!="en" or pieces[0][2]!="en" or len(sentence)>150
            or any(p[1:]!=pieces[0][1:] for p in pieces)
            or pieces[0][1].startswith(("google:", "volc:"))):
        return pieces
    voice, lang = pieces[0][1:]
    if not (hint.breaks or hint.pauses or hint.joined):
        # A focus or tempo alone must not change which words reach a model
        # together. Re-plan only if the original cut splits the focus itself.
        offsets=[]
        end=0
        for part,_,_ in pieces[:-1]:
            end+=len(part)
            offsets.append(end)
            while end<len(sentence) and sentence[end]==" ":
                end+=1
        if not hint.focus or not any(hint.focus[0]<i<hint.focus[1] for i in offsets):
            return pieces
    mandatory = (0,*hint.pauses,len(sentence))
    if any(len(sentence[a:b].split())<2 for a,b in zip(mandatory,mandatory[1:])):
        return pieces
    cuts = []
    for a,b in zip(mandatory,mandatory[1:]):
        while b-a>56:
            possible = [i for i in range(a+18,min(b-7,a+54)) if sentence[i]==" "
                        and i not in hint.joined and not (hint.focus and hint.focus[0]<i<hint.focus[1])]
            if not possible:
                return pieces
            a = min(possible,key=lambda i: abs(i-a-36) - (15 if i in hint.breaks else 0))
            cuts.append(a)
        cuts.append(b)
    return [(sentence[a:b].strip(),voice,lang) for a,b in zip([0]+cuts,cuts)]
