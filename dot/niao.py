"""Read the original v1 NIAONiao ZIP in memory and render Mandarin speech, one syllable at a time."""
from __future__ import annotations

import base64
from functools import lru_cache
import math
from pathlib import PurePosixPath
import re
import sys
import zipfile

import numpy as np
from .paths import ASR_HOME

RATE = 44100
LIMIT = 128*1024*1024
DIGITS = str.maketrans("0123456789","零一二三四五六七八九")
ALIASES = {"gen":"gen_a","ng":"en","n":"en","m":"me","hm":"heng","hng":"heng",
           "lo":"luo","yo":"you","shei":"shei","lia":"lia","dia":"dia","rua":"ruo","lue":"lve","nue":"nve"}
# Fundamental-frequency contours at four equidistant points in the voiced section.
PITCH = {1:(1.16,1.18,1.17,1.14), 2:(.91,.89,1.03,1.19), 3:(.90,.76,.74,.91),
         4:(1.23,1.09,.92,.78), 5:(.88,.89,.86,.84)}


def supports(text):
    return not re.search(r"[a-zA-Z\u3040-\u30ff\uac00-\ud7af]",text)


@lru_cache(maxsize=1)
def _pinyin():
    location = str(ASR_HOME / "wake")
    if location not in sys.path:
        sys.path.append(location)
    from pypinyin import lazy_pinyin, Style
    return lazy_pinyin, Style.TONE3


def syllables(text):
    from .speech_text import mandarin_reading
    reader,style=_pinyin()
    normalized=text.translate(DIGITS)
    phones=reader(normalized,style=style,errors=lambda s:list(s),neutral_tone_with_five=True,
                  tone_sandhi=True)
    for index,token in enumerate(phones):
        token = mandarin_reading(normalized, index, token)
        if token=="ge2" and normalized.startswith("葛平",index):
            token="ge3"
        if token in "，、,。？?！!；;.…：:\n":
            yield token,0
        elif re.fullmatch(r"[a-zv]+[1-5]",token):
            yield ALIASES.get(token[:-1],token[:-1]),int(token[-1])
        elif token.isalnum():
            raise ValueError(f"No Mandarin syllable for {token}")


def _members(path):
    # The VOMA header precedes the original ZIP bytes, which zipfile supports directly.
    with zipfile.ZipFile(path,metadata_encoding="gbk") as z:
        if len(z.infolist()) > 256:
            raise ValueError("Too many entries in the voicebank")
        for key,limit in (("inf.d",1024*1024),("voice.d",LIMIT)):
            entries=[x for x in z.infolist() if PurePosixPath(x.filename.replace("\\","/")).name.lower()==key]
            if len(entries)!=1 or entries[0].file_size > limit or entries[0].flag_bits & 1:
                raise ValueError("Invalid v1 voicebank file "+key)
            item=entries[0]
            with z.open(item) as src:
                raw=src.read(limit+1)
            if not raw or len(raw)>limit or len(raw)!=item.file_size:
                raise ValueError("Invalid voicebank length")
            yield raw


class Voicebank:
    def __init__(self,path):
        index,self.audio = _members(path)
        rows=[base64.b64decode(r,validate=True).decode("utf-8").split() for r in index.splitlines() if r]
        if len(rows)<3 or rows[0]!=["v1"] or not rows[1] or int(rows[1][0])!=len(rows)-2 or len(rows)>4000:
            raise ValueError("Unsupported NIAONiao voicebank")
        self.table={}
        self.cache={}
        for row in rows[2:]:
            if len(row)!=8 or not re.fullmatch("[a-z_0-9-]{1,24}",row[0]):
                raise ValueError("Invalid phoneme entry")
            key=row[0]
            start,size,head,tail=map(int,row[1:5])
            freq=float(row[5])
            if (start<0 or start%2 or size%2 or size>RATE*6 or start+size>len(self.audio) or
                    not 0<=head<tail<=size//2 or not 54<=freq<=600 or key in self.table):
                raise ValueError("Invalid sample bounds: "+key)
            self.table[key]=(start,size//2,head,tail,freq)
        if not self.table:
            raise ValueError("Empty voicebank")

    def clip(self,key):
        if key in self.cache:
            return self.cache[key]
        start,size,left,right,frequency=self.table[key]
        x=np.frombuffer(self.audio,dtype="<i2",count=size,offset=start).astype(np.float32)/32768.
        x-=x.mean()
        active=np.flatnonzero(abs(x)>max(.002,float(np.max(abs(x)))*.014))
        if not len(active):
            raise ValueError("Silent sample")
        first=max(0,min(left,int(active[0])-150))
        last=min(size,max(right,int(active[-1])+250))
        y=x[first:last].copy()
        y*=min(4.,.14/(.0001+np.mean(y*y)**.5),.95/(.0001+np.max(abs(y))))
        self.cache[key]=(y,max(0,left-first),right-first,frequency)
        return self.cache[key]

    def _render(self,key,tone,duration,base):
        """Pitch-synchronous overlap-add, with consonants kept at their original rate."""
        x,head,end,freq=self.clip(key)
        target=round(RATE*duration)
        head=min(head,int(.50*target))
        release=min(len(x)-end,int(.17*target))
        stop=len(x)-max(0,release)
        period=RATE/freq
        win=min(round(period*1.12),max(15,(stop-head)//3))
        window=np.hanning(2*win+1).astype(np.float32)
        # Recenter each analysis window on a nearby excitation peak.
        start=min(stop-win,max(head+win,win))
        marks=[]
        pos=start
        while pos<stop-win:
            i=round(pos)
            band=round(period*(.48 if not marks else .21))
            left=max(win,i-band)
            right=min(len(x)-win,i+band+1)
            if right<=left:
                break
            point=left+int(np.argmax(x[left:right]))
            marks.append(point)
            pos=point+period
        body=target-head-release
        if len(marks)<2 or body<=win*2:
            y=np.interp(np.linspace(0,len(x)-1,target),np.arange(len(x)),x).astype(np.float32)
        else:
            y=np.zeros(target+4*win,np.float32)
            weights=np.zeros_like(y)
            out=head
            contour=PITCH[tone]
            while out<target-release+win:
                progress=min(1.,(out-head)/body)
                q=progress*3
                a=min(2,int(q))
                hz=base*(contour[a]+(contour[a+1]-contour[a])*(q-a))
                center=marks[round(progress*(len(marks)-1))]
                i=round(out)+win
                y[i:i+2*win+1]+=x[center-win:center+win+1]*window
                weights[i:i+2*win+1]+=window
                out+=RATE/hz
            y=y[2*win:2*win+target]/np.maximum(.3,weights[2*win:2*win+target])
            if head:
                n=min(win,head)
                y[:head-n]=x[:head-n]
                fade=np.linspace(0,1,n)
                y[head-n:head]=x[head-n:head]*(1-fade)+y[head-n:head]*fade
            if release:
                n=min(win,release)
                fade=np.linspace(0,1,n)
                y[-release:][:n]=y[-release:][:n]*(1-fade)+x[-release:][:n]*fade
                y[-release:][n:]=x[-release:][n:]
        n=min(round(.009*RATE),len(y)//4)
        y[:n]*=np.linspace(0,1,n)
        y[-n:]*=np.linspace(1,0,n)
        # The crossfade otherwise masks the short burst of an unaspirated
        # initial. Keep its closure separate from the preceding vowel.
        if key.startswith(("b","d","g","j","z")):
            length=min(round(.021*RATE),len(y))
            y[:length]*=np.interp(np.arange(length),[0,.4*length,length],[3.,3.,1.])
            y=np.pad(y,(round(.013*RATE),0))
        return y

    def generate(self,text,speed=1.08):
        units=list(syllables(text))
        if not units or not any(tone for _,tone in units):
            raise ValueError("No Mandarin phonemes")
        chunks=[]
        overlap=int(.011*RATE)
        count=0
        for i,(key,tone) in enumerate(units):
            if not tone:
                if count:
                    chunks.append(np.zeros(round(RATE*(.128 if key in "、,，:：" else .21)),np.float32))
                count=0
                continue
            if key not in self.table:
                raise ValueError("Missing Mandarin unit "+key)
            final=i+1==len(units) or not units[i+1][1]
            duration=(.20 if tone==5 else .246) + (.062 if final else 0)
            hz=167*max(.89,1-count*.012)
            if final and i+1<len(units) and units[i+1][0] in "？?":
                hz*=1.13
            part=self._render(key,tone,duration/max(.75,min(1.45,speed)),hz)
            if count:
                chunks[-1][-overlap:]+=part[:overlap]
                part=part[overlap:]
            chunks.append(part)
            count+=1
        return np.concatenate(chunks),RATE
