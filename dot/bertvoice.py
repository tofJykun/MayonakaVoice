"""Self-contained BertVITS2pp voices. CPU text context, native four-language acoustic pipeline."""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
import zlib

import numpy as np

from .runtime import require_memory, voice_load_cost


def lexicon(pack):
    n = pack.meta["blocks"][0]
    with pack.verify().open("rb") as src:
        src.seek(pack.offset)
        data = src.read(n)
    undo = zlib.decompressobj()
    try:
        payload = undo.decompress(data, 10*1024**2)
    except zlib.error as e:
        raise ValueError("Damaged pronunciation data") from e
    if not undo.eof or undo.unused_data or undo.unconsumed_tail:
        raise ValueError("Damaged pronunciation data")
    tables = json.loads(payload)
    limits = {"vocab": (58483,58483), "symbols": (735,735), "words": (110000,160000), "syllables": (400,460)}
    if not isinstance(tables, dict) or any(not isinstance(tables.get(k),dict)
                         or not low<=len(tables[k])<=high for k,(low,high) in limits.items()):
        raise ValueError("Incompatible pronunciation data")
    for name in ("symbols", "vocab"):
        if any(type(v) is not int or not 0 <= v < len(tables[name]) for v in tables[name].values()):
            raise ValueError("Invalid pronunciation index")
    if [tables["symbols"].get(k) for k in ("sop","eop","blank")] != [732,733,734]:
        raise ValueError("Incorrect phone inventory")
    return tables


def subwords(word, vocab):
    """Greedy WordPiece on a pre-tokenized English word or a CJK character."""
    if word in vocab:
        return [vocab[word]]
    if not word or len(word) > 100:
        return [100]
    out = []
    for item in re.findall(r"[a-zA-Z0-9]+|[^a-zA-Z0-9]", word):
        start = 0
        prefix = ""
        tokens = []
        while start < len(item):
            for end in range(len(item), start, -1):
                key = prefix + item[start:end]
                if key in vocab:
                    tokens.append(vocab[key])
                    start = end
                    prefix = "##"
                    break
            else:
                tokens = [100]
                break
        out.extend(tokens)
    return out or [100]


_NUMS = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_TENS = "- - twenty thirty forty fifty sixty seventy eighty ninety".split()


def english_number(n):
    if n<20:
        return _NUMS[n]
    if n<100:
        return _TENS[n//10] + (" "+_NUMS[n%10] if n%10 else "")
    for size, label in ((1000000,"million"), (1000,"thousand"), (100,"hundred")):
        if n >= size:
            return english_number(n//size)+" "+label+(" "+english_number(n%size) if n%size else "")


def english_units(text, tables):
    ids, words = tables["symbols"], tables["words"]
    def numeral(m):
        n = m[0]
        if len(n)>8 or n[0]=="0":
            return " ".join(_NUMS[int(c)] for c in n)
        return english_number(int(n))

    def sounds(key):
        if key == "mayonaka":
            return [ids[v] for v in "M AY1 OW0 N AA1 K AH0".split()]
        if key == "codex":
            return [ids[v] for v in "K OW1 D EH0 K S".split()]
        if key in words:
            value = words[key]
            if isinstance(value, str) and 0<len(value)<=50:
                return [ord(c)-256 for c in value]
            raise ValueError("Invalid English entry")
        if len(key)>2 and key.endswith("'s"):
            return sounds(key[:-2])+[ids["Z"]]
        return [p for c in key if c.isalpha() and c in words for p in [ord(t)-256 for t in words[c]]]

    text = unicodedata.normalize("NFKC", text).replace("’","'").replace("%"," percent")
    text = re.sub(r"(?<=[0-9])\.(?=[0-9])", " point ", text)
    text = re.sub("[0-9]+", numeral, text)
    units = []
    for item in re.findall(r"[a-zA-Z]+(?:'[a-zA-Z]+)?|[,.!?-]", text):
        pieces = list(item) if item.isupper() and 1 < len(item) <= 5 else [item]
        for piece in pieces:
            if piece in ",.!?-":
                phones = [ids[piece]]
            elif piece=="A":
                phones = [ids["EY1"]]
            else:
                phones = sounds(piece.lower())
            if phones:
                units.append((piece, phones))
    if units and sum(len(p) for _,p in units)<4:
        units[0][1].insert(0,ids[","])
    return units


def japanese_units(text, table):
    from .languages import plugin
    plugin("", "openjtalk", "jpdeps")
    import pyopenjtalk
    units = []
    for word in re.findall(r"[^.,!?、。！？\s]+|[.,!?、。！？]", text):
        if word in ".,!?、。！？":
            ch = word.translate(str.maketrans("、。！？",",.!?"))
            units.append((ch, [table[ch]]))
            continue
        parsed = pyopenjtalk.run_frontend(word)
        if not parsed:
            continue
        chars = "".join(str(d.get("pron") or d.get("string") or "") for d in parsed).replace("’","")
        labels = pyopenjtalk.make_label(parsed)
        phones = []
        def num(key, label):
            match = re.search(key,label)
            return int(match[1]) if match else -999
        for i, label in enumerate(labels[:-1]):
            current = re.search(r"-(.*?)\+",label)
            if not current or current[1]=="sil":
                continue
            p = current[1]
            if p=="pau":
                phones.append(table["_"])
                continue
            phones.append(table.get(p.lower() if p in "AEIOU" else p,table["UNK"]))
            pos, nxt = (num(r"\+(\d+)\+", lab) for lab in (label,labels[i+1]))
            if nxt==pos+1 and num(r"/A:(-?\d+)\+",label)==0 and pos!=num(r"/F:(\d+)_",label):
                phones.append(table["]"])
            elif pos==1 and nxt==2:
                phones.append(table["["])
        if not phones:
            continue
        chars = chars or word
        for j, ch in enumerate(chars):
            a, b = round(j*len(phones)/len(chars)), round((j+1)*len(phones)/len(chars))
            units.append((ch, phones[a:b]))
    return units


def korean_phones(text, table):
    from .hangul import syllables, number
    # Hangul surface forms share the same assimilation and liaison logic as Laura.
    vowels = "ㅏ ㅐ ㅣㅏ ㅣㅐ ㅓ ㅔ ㅣㅓ ㅣㅔ ㅗ ㅗㅏ ㅗㅐ ㅗㅣ ㅣㅗ ㅜ ㅜㅓ ㅜㅔ ㅜㅣ ㅣㅜ ㅡ ㅡㅣ ㅣ".split()
    tokens = []
    for word in re.findall(r"[가-힣]+|[,.!? ]", re.sub("[0-9]+", number, text)):
        if word == " ":
            tokens.append("空")
        elif word in ",.!?":
            tokens.append(word)
        else:
            for lead, vowel, tail in syllables(word):
                tokens.extend(lead + vowels[vowel] + (tail if tail != "·" else ""))
    return [table.get(t,table["停"]) for t in tokens]


def prepare(text, lang, tables, *, units=None):
    """Return ONNX inputs with the same interleaved blanks and contextual units as the source."""
    text = unicodedata.normalize("NFKC",text).translate(str.maketrans("。；;：:，、…", ".,,,,,,.")).strip()
    if not text or len(text)>400 or not any(c.isalnum() for c in text):
        raise ValueError("Empty or oversized phrase")
    if text[-1] not in ".,!?":
        text+="."
    if not lang:
        from .speech_text import spoken_language
        lang = spoken_language(text)
    if lang=="ko":
        elements = [(None, korean_phones(text, tables["symbols"]))]
    elif lang=="ja":
        elements = japanese_units(text, tables["symbols"])
    elif lang=="en":
        elements = english_units(text, tables)
    elif lang=="zh":
        from .semantic import pronounce_units
        elements = []
        for part in re.findall(r"[a-zA-Z]+(?:['-][a-zA-Z]+)*|[^a-zA-Z]+", text):
            if part[0].isascii() and part[0].isalpha():
                elements.extend(english_units(part, tables))
                continue
            if re.search(r"[\u3400-\u9fff0-9]", part):
                block = list(pronounce_units(part, tables["syllables"]))
                if block and block[-1][0]=="." and not part.rstrip().endswith("."):
                    block.pop()
                elements.extend(block)
            else:
                elements.extend((p,[tables["symbols"][p]]) for p in part if p in ",.!?")
    else:
        raise ValueError("Unsupported reading language")
    ids, repeats, phones = [101], [1], []
    for unit, values in elements:
        if units is not None:
            units.append((unit,len(phones),len(phones)+len(values)))
        subs = subwords(unit, tables["vocab"]) if unit else [0]
        plen = len(values)
        phones.extend(values)
        ids.extend(subs)
        q, rem = divmod(plen,len(subs))
        repeats.extend(2*(q+(j<rem)) for j in range(len(subs)))
    if not 2<=len(phones)<=240 or not all(type(p) is int and 0<=p<732 for p in phones):
        raise ValueError("No valid speech or unsupported phone sequence")
    if len(ids)>510:
        raise ValueError("Oversized text context")
    last = max(i for i,c in enumerate(repeats) if c)
    repeats[last] -= 1
    repeats.append(1)
    ids.append(102)
    full = np.full((1,len(phones)*2+1),734,np.int64)
    full[0,0],full[0,-1] = 732,733
    full[0,1:-1:2] = phones
    if sum(repeats)!=full.shape[1]:
        raise ValueError("Mismatched context and phonemes")
    return np.array(ids,np.int64),full,np.array(repeats,np.int64)


def _nuclei(text, lang, units, phones, focus, symbols):
    """Map a word span to stressed vowels / Mandarin finals, never to BERT subwords."""
    if (lang not in ("zh","en") or type(focus) is not tuple or len(focus)!=2
            or any(type(i) is not int for i in focus)):
        return ()
    start, stop = focus
    raw = text.strip().rstrip(".!?。！？")
    if (not 0<=start<stop<=len(raw) or stop-start==len(raw)
            or not re.fullmatch(r"[\u3400-\u9fff]{4,40}" if lang=="zh" else
                                r"[a-zA-Z]+(?:[ '’-][a-zA-Z]+)*",raw)):
        return ()
    if lang=="zh" and stop-start>4:
        return ()
    stressed = ({v for k,v in symbols.items() if re.fullmatch("[A-Z]{2}1",k)}
                if lang=="en" else set())
    position = 0
    selected = []
    for word,a,b in units:
        if not word or word in (".","!","?"):
            continue
        while position<len(raw) and raw[position]==" ":
            position+=1
        if not raw.startswith(word,position):
            return ()
        end=position+len(word)
        if position<stop and end>start:
            if position<start or end>stop:
                return ()
            if lang=="zh" and b-a==2:
                selected.append(2*b-1)
            elif lang=="en":
                selected.extend(i for i in range(2*a+1,2*b,2) if phones[0,i] in stressed)
            else:
                return ()
        position=end
    return tuple(selected) if position==len(raw) and 1<=len(selected)<=4 else ()


def expand(prior, speed, rng, *, nuclei=(), intervals=None):
    if (prior.ndim!=3 or prior.shape[:2]!=(1,385) or not 5<=prior.shape[2]<=481
            or not np.isfinite(prior).all()):
        raise ValueError("Invalid acoustic prior")
    ratio = max(.68,min(1.5,1.08/max(.1,speed)))
    lengths = np.ceil(np.exp(np.clip(prior[0,-1],-10.,6.))*ratio).astype(np.int64)
    frames = int(lengths.sum())
    if not 5<=frames<=1600 or lengths.max()>300:
        raise ValueError("Unexpected speech duration")
    mean, logs = (np.repeat(v,lengths,axis=2) for v in np.split(prior[:,:384],2,axis=1))
    values = mean + .6*rng.standard_normal(mean.shape,dtype=np.float32)*np.exp(np.clip(logs,-15.,4.))
    if not nuclei or intervals is None or frames>1596:
        return values
    # Keep every original noise draw. Only the inserted frames consume new
    # draws, so changing the focus does not re-sample the entire utterance.
    edges = np.r_[0,np.cumsum(lengths)]
    chunks = []
    offset = extra = 0
    for i in nuclei:
        if i%2!=1 or not 1<=i<len(lengths)-1 or not 3<=lengths[i]<=32:
            continue
        left, right = int(edges[i]), int(edges[i+1])
        center = (left+right)//2
        count = min(4-extra, 1 + int(lengths[i]>=18))
        if not count:
            break
        noise = rng.standard_normal((1,192,count),dtype=np.float32)
        added = mean[:,:,center:center+1]+.6*noise*np.exp(np.clip(logs[:,:,center:center+1],-15.,4.))
        chunks.extend((values[:,:,offset:center], added))
        intervals.append(((left+extra)*512, (right+extra+count)*512))
        offset = center
        extra += count
    if extra:
        values = np.concatenate([*chunks,values[:,:,offset:]],axis=2)
    return values


class Voice:
    engine = "bvp"

    def __init__(self, pack, *, gpu=False, threads=4):
        from .ort import Session
        require_memory(voice_load_cost("bvp", gpu))
        self.name, self.fingerprint = pack.key, pack.fingerprint
        self.provider = "CUDAExecutionProvider" if gpu else "CPUExecutionProvider"
        self.meta = pack.meta
        self.data = lexicon(pack)
        offset = pack.offset+self.meta["blocks"][0]
        self.sessions = []
        try:
            for i, size in enumerate(self.meta["blocks"][1:]):
                require_memory((540,260,680 if gpu else 520)[i])
                session = Session(pack.path,gpu=gpu and i==2,threads=threads,
                                  region=(offset,size,pack.fingerprint), shrink_cpu=True, context_model=i==0)
                self.sessions.append(session)
                offset+=size
        except Exception:
            self.close()
            raise

    def close(self):
        for session in self.sessions:
            session.close()
        self.sessions.clear()
        self.data = None

    def speak(self, text, speed=1.08, *, cancelled=None, lang="", focus=None):
        def check():
            if cancelled and cancelled.is_set():
                raise InterruptedError("Stopped")
        check()
        units = [] if focus else None
        ids, phones, counts = prepare(text,lang,self.data,units=units)
        nuclei = _nuclei(text,lang,units,phones,focus,self.data["symbols"]) if focus else ()
        rng = np.random.default_rng(int.from_bytes(hashlib.sha256(text.encode()).digest()[:8],"little"))
        context, encoder, decoder = self.sessions
        if lang == "ko":
            bert = np.zeros((1,phones.shape[1],1024),np.float32)
        else:
            positions = np.arange(len(ids))
            mask = np.where(np.abs(positions[:,None]-positions[None,:])>64,-1.e4,0.).astype("f")
            hidden = context.run(None,dict(tokens=ids,local_mask=mask))[0]
            if hidden.shape!=(len(ids),1024) or not np.isfinite(hidden).all():
                raise ValueError("Invalid language context")
            hidden[[0,-1]] = 0
            bert = np.repeat(hidden,counts,axis=0)[None]
        check()
        noise = rng.standard_normal((1,2,phones.shape[1]),dtype=np.float32)*.8
        prior = encoder.run(None,dict(phones=phones,bert=bert,noise=noise))[0]
        if prior.shape != (1,385,phones.shape[1]):
            raise ValueError("Wrong speech duration output")
        intervals = []
        values = expand(prior,speed,rng,nuclei=nuclei,intervals=intervals)
        check()
        require_memory(min(512, 128+values.shape[2]//3), active=True)
        wave = decoder.run(None,dict(latent=values))[0].reshape(-1)
        if len(wave)!=512*values.shape[2] or not np.isfinite(wave).all() or np.max(abs(wave))<.001:
            raise ValueError("Invalid decoder audio")
        check()
        if intervals:
            from .word_focus import fade_gain
            for left,right in intervals:
                wave=fade_gain(wave,left,right,44100)
        return wave,44100
