"""Local v2Pro speech inference. No Torch, network requests or dynamic Python plug-ins."""
from __future__ import annotations

import re
import unicodedata

import numpy as np


_DIGITS = "零一二三四五六七八九"


def _quantity(digits, *, initial=True):
    if digits.startswith("0") or len(digits) > 8:
        return "".join(_DIGITS[int(c)] for c in digits)
    if len(digits) > 4:
        high, low = digits[:-4], digits[-4:]
        return _quantity(high) + "万" + (("零" if low[0] == "0" else "") +
                                      _quantity(low.lstrip("0"), initial=False) if int(low) else "")
    result = ""
    for i, c in enumerate(digits):
        place = len(digits)-i-1
        if c == "0":
            if result and not result.endswith("零") and int(digits[i:]):
                result += "零"
        else:
            if not (initial and i == 0 and place == 1 and c == "1"):
                result += _DIGITS[int(c)]
            result += ("", "十", "百", "千")[place]
    return result


def _numbers(text):
    digits = lambda s: "".join(_DIGITS[int(ch)] for ch in s)
    text = re.sub(r"(?<![0-9])([0-9]{2,4})(?=年)", lambda m: digits(m[1]), text)
    text = re.sub(r"(?<![0-9])([01]?[0-9]|2[0-3]):([0-5][0-9])(?![0-9])",
                  lambda m: _quantity(str(int(m[1]))) + "点" +
                  ("整" if m[2] == "00" else _quantity(m[2]) + "分"), text)
    def number(m):
        whole, fraction, percent = m.groups()
        return ("百分之" if percent else "") + _quantity(whole) + ("点"+digits(fraction) if fraction else "")
    return re.sub(r"([0-9]+)(?:\.([0-9]+))?(%?)", number, text)


def mandarin(text):
    text = _numbers(unicodedata.normalize("NFKC", text))
    text=unicodedata.normalize("NFKC",text).translate(str.maketrans(
        {"。":".","、":",",";":",",":":",","～":",","~":",","—":",","…":"."}))
    letters={"A":"诶","B":"比","C":"西","D":"迪","E":"伊","F":"艾弗","G":"吉","H":"艾尺",
             "I":"艾","J":"杰","K":"开","L":"艾尔","M":"艾姆","N":"恩","O":"欧","P":"批",
             "Q":"丘","R":"阿尔","S":"艾斯","T":"提","U":"优","V":"维","W":"达布留",
             "X":"艾克斯","Y":"歪","Z":"贼德"}
    text=re.sub("[a-zA-Z]",lambda m:letters[m[0].upper()],text)
    text=re.sub(r"[^\u3400-\u9fff.,!?]","",text)
    text=re.sub(r"[.,!?]+",lambda m:m[0][-1],text)
    if not re.search(r"[\u3400-\u9fff]",text):
        raise ValueError("No readable text")
    if text[-1] not in ".,!?":
        text+="."
    return text


def pronounce_units(text, table):
    from .wake import _pinyin
    from .speech_text import mandarin_reading
    if _pinyin() is None:
        raise RuntimeError("请安装拼音组件。 / Install the pinyin component.")
    from pypinyin import lazy_pinyin, Style
    text = mandarin(text)
    syllables=lazy_pinyin(text,style=Style.TONE3,neutral_tone_with_five=True,tone_sandhi=True,
                          errors=lambda x:list(x))
    for index, (character, value) in enumerate(zip(text, syllables, strict=True)):
        value = mandarin_reading(text, index, value)
        if value in ",.!?" and len(value)==1:
            yield character, [table[value]]
        else:
            word=value[:-1].replace("ü","v") if value[-1:] in "12345" else value
            tone=int(value[-1]) if value[-1:] in "12345" else 5
            if word not in table:
                raise ValueError("Unsupported pronunciation: "+value)
            yield character, [table[word][0],table[word][tone]]


def pronounce_ids(text, table):
    phones = [p for _,unit in pronounce_units(text, table) for p in unit]
    if not 2<=len(phones)<=288:
        raise ValueError("Invalid phoneme sequence length")
    return phones


def next_token(logits,previous,rng,minimum,temperature,top_k=5,penalty=1.35):
    scores=np.array(logits,dtype=np.float64,copy=True).reshape(-1)
    if len(scores)!=1025 or not np.isfinite(scores).all():
        raise ValueError("Invalid semantic scores")
    if previous:
        ids=np.fromiter(set(previous),dtype=np.int64)
        scores[ids]=np.where(scores[ids]<0.,scores[ids]*penalty,scores[ids]/penalty)
    if len(previous)<minimum:
        scores[-1]=-np.inf
    if scores.argmax()==1024:
        return 1024
    if temperature<=0 or top_k<=1:
        return int(scores.argmax())
    best=np.argpartition(scores,-top_k)[-top_k:]
    prob=np.exp((scores[best]-scores[best].max())/temperature)
    prob/=prob.sum()
    return int(rng.choice(best,p=prob))


def semantics(engine,ref_text,ref_audio,phones,rng,*,temperature=.65,top_k=5,penalty=1.35,
              cancelled=None,context=None,bounded=False):
    """Use one causal mask and a bounded key/value cache for both prefill and decoding."""
    text=ref_text+phones
    t,a=len(text),len(ref_audio)
    n=t+a
    if not 1<=t<=512 or not 5<=a<=330 or n>768:
        raise ValueError("Invalid prompt length")
    limit=min(650,max(50,len(phones)*6+28),1023-a)
    minimum=min(48,max(4,len(phones)//2))
    data=dict(tokens=np.asarray(text+[x+732 for x in ref_audio],np.int64),
              positions=np.r_[np.arange(t),np.arange(1024,1024+a)].astype(np.int64),
              context=np.zeros((n,1024),np.float32),past=np.zeros((48,1,512),np.float32),
              mask=np.zeros((n,n+1),np.float32))
    if context is not None:
        data["context"][:t]=context
    data["mask"][:,0]=-10000.
    data["mask"][:t,-a:]=-10000.
    data["mask"][t:,-a:]=np.triu(np.full((a,a),-10000.,np.float32),1)
    seq=[]
    cache=np.zeros((48,n+limit,512),np.float32) if bounded else None
    scratch=[None,None]
    blank=np.zeros((1,1024),np.float32)
    for step in range(limit):
        if cancelled and cancelled.is_set():
            raise InterruptedError("Stopped")
        logits,kv=engine.run(["logits","present"],data)
        if kv.shape!=(48,1 if step else n,512) or kv.dtype!=np.float32:
            raise ValueError("Invalid semantic cache")
        token=next_token(logits,seq,rng,minimum,temperature,top_k,penalty)
        if token==1024:
            break
        seq.append(token)
        # Only new K/V rows leave ONNX. A bounded decoder reads the valid
        # prefix, avoiding a multi-megabyte allocation and copy per token.
        used=n+step
        if bounded:
            cache[:,used-kv.shape[1]:used]=kv
            past=cache
        elif step:
            index=step%2
            if scratch[index] is None:
                scratch[index]=np.empty((48*512*(n+limit),),np.float32)
            past=scratch[index][:48*512*used].reshape(48,used,512)
            past[:,:used-1]=data["past"]
            past[:,used-1:]=kv
        else:
            past=kv
        data=dict(tokens=np.array([732+token],np.int64),positions=np.array([1024+a+step],np.int64),
                  context=blank,past=past,mask=np.zeros((1,used+1),np.float32))
    if len(seq)>=limit or len(seq)<3:
        raise RuntimeError("语句超出合成范围。 / Utterance exceeded decoding limits.")
    return seq


def waveform(engine,sequence,phones,rng,noise=.47,*,aligned=False,focus=None,spoken="",gain=1060):
    data=dict(semantic=np.asarray([sequence],np.int64),phones=np.asarray([phones],np.int64),
              noise=rng.standard_normal((1,192,2*len(sequence)),dtype=np.float32)*noise)
    # Leave the optional head in the graph on ordinary turns. Never fetch a
    # whole attention stack or repeat inference for a timing estimate.
    want = (aligned and focus is not None and 2*len(sequence) <= 600 and len(phones) <= 81
            and getattr(engine,"outputs",None) != (b"waveform",))
    outputs = engine.run((["waveform", "phone_attention"] if want else ["waveform"]) if aligned else None,data)
    y=outputs[0].reshape(-1)
    if y.size!=len(sequence)*1280 or not np.isfinite(y).all() or np.max(abs(y))<.002:
        raise RuntimeError("Bad v2Pro audio")
    y = y*(.90/max(.55,float(abs(y).max())))
    if want and len(outputs)==2:
        from .word_focus import emphasize
        y = emphasize(y,outputs[1],spoken,focus,gain)
    return y


class Voice:
    """The selected speaker owns two immutable graphs in the same file."""
    engine="gsv"

    def __init__(self,pack,*,gpu=False,threads=4):
        from .ort import Session
        from .runtime import require_memory, reserving_gpu, voice_load_cost
        require_memory(voice_load_cost("gsv", gpu))
        path=pack.verify()
        n=pack.meta["semantic_bytes"]
        self.meta=pack.meta
        from .phrasing import speech_protocol
        self.protocol=speech_protocol(pack.meta)
        self.name=pack.key
        self.provider = "CUDAExecutionProvider" if gpu else "CPUExecutionProvider"
        self.fingerprint=pack.fingerprint
        # Four workers and a short backoff window won on the bounded
        # one-token decoder. Disable spinning when reserving CPU/GPU time.
        self.gpt=Session(path,gpu=False,threads=min(4,threads),outputs=("logits","present"),
                         spin_us=140 if threads>=4 and not reserving_gpu() else 0,
                         region=(pack.offset,n,pack.fingerprint))
        try:
            require_memory(670)
            self.acoustic=Session(path,gpu=gpu,threads=threads,
                                  outputs=("waveform","phone_attention") if self.protocol.aligned else None,
                                  region=(pack.offset+n,pack.meta["size"]-n,pack.fingerprint))
        except Exception:
            self.gpt.close()
            raise

    def close(self):
        self.acoustic.close()
        self.gpt.close()

    def speak(self,text,speed=1.08,*,cancelled=None,lang="zh",focus=None):
        import hashlib
        phones=pronounce_ids(text,self.meta["syllables"])
        # Stable pronunciation and prosody for replay without retaining any
        # sentence text or audio after the turn.
        seed=int.from_bytes(hashlib.sha256(text.encode("utf8")).digest()[:8],"little")
        rng=np.random.default_rng(seed)
        seq=semantics(self.gpt,self.meta["phones"],self.meta["codes"],phones,rng,cancelled=cancelled,
                      bounded=self.meta.get("cache_layout")=="bounded")
        if cancelled and cancelled.is_set():
            raise InterruptedError("Stopped")
        spoken = ""
        if self.protocol.aligned and focus is not None and lang=="zh":
            spoken = mandarin(text)
            if (not re.fullmatch(r"[\u3400-\u9fff]{4,40}[.!?]?", spoken)
                    or text.strip().rstrip("。？！!?….") != spoken.rstrip(".!?")):
                focus = None
        else:
            focus = None
        y=waveform(self.acoustic,seq,phones,rng,aligned=self.protocol.aligned,focus=focus,
                   spoken=spoken,gain=self.protocol.focus_gain)
        if abs(speed-1.08)>.015:
            import parselmouth
            from parselmouth.praat import call
            source=parselmouth.Sound(y,sampling_frequency=32000)
            ratio=max(.67,min(1.48,1.08/max(.1,speed)))
            changed=call(source,"Lengthen (overlap-add)",78.,530.,ratio)
            y=changed.values[0].astype(np.float32)
        return y,32000
