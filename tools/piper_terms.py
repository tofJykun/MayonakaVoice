"""Build and verify a small, reversible Mandarin reading table for two optional Piper front ends.

No model conversion, code in a voice pack, runtime Python import or external FST compiler.
The optional installation action accepts only the exact upstream or generated dictionaries.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
from pathlib import Path
import os
import re
import string
import struct
import sys
from tempfile import NamedTemporaryFile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from dot import library
from dot.paths import TTS_HOME

VOICES=("piper:xiao_ya","piper:chaowen")
BASE="003e76f89fec389ec109b557f47cc315a1ac31a99091f0cc9d15949f9024416b"
FST="new_heteronym.fst"
LEX="lexicon.txt"
WORK=ROOT/".work/piper-terms"
BACKUP=WORK/"upstream.txt"

# Approximate letter names using only the phones of these Mandarin voices. A
# dictionary entry consumes a complete familiar sequence before the single-letter fallback.
LETTERS=(
    "ei1","bi1","xi1","di1","yi1","ai4 fu1","ji1","ei1 chi4","ai1",
    "jie4","kei1","ai1 ou1","ai1 mu3","en1","ou1","pi1","qiu1","a1 er2",
    "ai4 si1","ti1","you1","wei1","da2 bu5 liu1","ai4 ke4 si1","wai1","zei2 de2",
)
TERMS={
    "api":"ei4 pi1 ai1","pdf":"pi1 di1 ai1 fu5","usb":"you1 ai1 si5 bi1",
    "python":"pai4 sen1","codex":"kou4 de2 ke4 si1","mayonaka":"ma3 yao1 na4 ka3",
    "voice":"wo4 yi1 si1","windows":"wen1 dou4 si1","linux":"lin2 na4 ke4 si1",
    "mac":"mai4 ke4","chrome":"ke4 luo2 mu3","edge":"ai4 ji2","firefox":"fa1 ye3 fu2 ke4 si1",
    "google":"gu3 ge1","microsoft":"mai4 ke4 ruo3 sao4 fu4 te4",
    "java":"jia1 wa3","script":"si1 ke4 li3 pu3 te4","node":"nuo4 de2",
    "git":"ji2 te4","github":"ji2 te4 ha1 bu5","docker":"dao1 ke4","conda":"kang1 da2",
    "pip":"pi1 pu5","numpy":"na4 mu3 pai4","torch":"tuo1 chi4","pytorch":"pai4 tuo1 chi4",
    "cuda":"ku4 da2","nvidia":"ying1 wei1 da2","intel":"ying1 te4 er3","ryzen":"rui4 long2",
    "excel":"ai4 ke4 sai4 er3","word":"wo4 de2","powerpoint":"pao1 er3 po1 yin1 te4",
    "office":"ao4 fei4 si1","teams":"ti1 mu3 si1","zoom":"zu1 mu3",
    "unity":"you1 ni2 ti4","blender":"bu4 lan2 de2","photoshop":"fo2 tuo1 xiu4 pu5",
    "markdown":"ma3 ke4 dang1","latex":"la1 tai1 he4","json":"jie2 sen1","yaml":"ya3 mu3",
    "chat":"cha4 te4","open":"ou1 pen1","audio":"ao4 di2 ou1","piper":"pai4 po5",
    "wifi":"wai1 fai1","pixel":"pi1 ke4 se4 er3","video":"wei2 di2 ou1","app":"ai4 pu5",
    "alpha":"a1 er3 fa3","beta":"bei4 ta3","gamma":"ga1 ma3","delta":"de2 er3 ta3",
    "theta":"xi1 ta3","lambda":"lan2 mu3 da2","sigma":"xi1 ge2 ma3","omega":"ou1 mi3 ga1",
    "server":"se4 wo5","model":"mo2 dou5","demo":"dei1 mou4","hello":"ha1 lou2",
    "world":"wo4 er3 de2","test":"tai4 si1 te4","data":"dei1 ta4",
}
INITIALS="zh ch sh b p m f d t n l g k h j q x r z c s y w".split()


def digest(data):
    return sha256(data).hexdigest()


def fullwidth(word):
    if not re.fullmatch("[a-zA-Z]{1,10}",word):
        raise ValueError("One to ten Latin letters required")
    return "".join(chr(ord(c)+0xfee0) for c in word.lower())


def alphabet_fst():
    # Standard OpenFst VectorFst, tropical weights, serialized as UTF-8 bytes.
    # Each leading letter emits the first byte. Two acyclic epsilon arcs complete
    # the full-width lower-case character. All other input bytes are identity arcs.
    # This lets the native phrase matcher recover unknown initialisms letter by letter.
    pack=struct.pack
    header=pack("<Ii6si8siiQqqq",0x7EB2FDD6,6,b"vector",8,b"standard",2,0,3,0,53,0)
    states=bytearray(pack("<fq",0.,255))
    for code in range(1,256):
        lower=code|32
        if 97<=lower<=122:
            states.extend(pack("<iifi",code,0xef,0.,1+2*(lower-97)))
        else:
            states.extend(pack("<iifi",code,code,0.,0))
    for index in range(26):
        states.extend(pack("<fqiifi",float("inf"),1,0,0xbd,0.,2+2*index))
        states.extend(pack("<fqiifi",float("inf"),1,0,0x81+index,0.,0))
    return header+states


def phones(reading,allowed):
    parts=[]
    for syllable in reading.split():
        if not re.fullmatch(r"[a-z]+[1-5]",syllable):
            raise ValueError("Bad syllable "+syllable)
        start=next((x for x in INITIALS if syllable.startswith(x)),"")
        parts.extend([start or "Ø",syllable[len(start):-1],syllable[-1],"_"])
    if not parts or not set(parts)<=allowed:
        raise ValueError("Unsupported phone "+str(set(parts)-allowed))
    return " ".join(parts)


def supplement(tokens):
    allowed={x.split()[0] for x in tokens.decode().splitlines() if x.split()}
    pairs=dict(zip(string.ascii_lowercase,LETTERS,strict=True))
    if pairs.keys() & TERMS.keys():
        raise ValueError("Conflicting letter")
    pairs.update(TERMS)
    return "".join(fullwidth(k)+" "+phones(v,allowed)+"\n" for k,v in sorted(pairs.items())).encode()


def build(base,tokens):
    if digest(base)!=BASE or not base.endswith(b"\n"):
        raise ValueError("Unknown Piper dictionary. No changes made.")
    tail=supplement(tokens)
    return base+tail,alphabet_fst()


def write_file(path,data):
    if path.is_symlink():
        raise ValueError("Refusing a symbolic link")
    path.parent.mkdir(parents=True,exist_ok=True)
    with NamedTemporaryFile(dir=path.parent,prefix=path.name+".",suffix=".partial",delete=False) as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
        tmp=Path(handle.name)
    try:
        if tmp.read_bytes()!=data:
            raise IOError("Failed to stage "+path.name)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def files(home):
    home=Path(home).resolve(strict=True)
    for voice in VOICES:
        folder=library.voice_path(home,voice)
        if not folder.resolve(strict=True).is_relative_to(home):
            raise ValueError("Indirect destination")
        for name in (LEX,FST,"tokens.txt"):
            if (folder/name).is_symlink():
                raise ValueError("Unexpected link")
        yield voice,folder


def inspect(folder):
    current=(folder/LEX).read_bytes()
    tokens=(folder/"tokens.txt").read_bytes()
    # A copied portable installation has no build directory. The generated
    # appendix can be peeled off only if the remaining bytes hash to BASE.
    raw=current if digest(current)==BASE else current.removesuffix(supplement(tokens))
    updated,fst=build(raw,tokens)
    if BACKUP.exists() and BACKUP.read_bytes()!=raw:
        raise ValueError("Existing backup differs. No changes made.")
    if current not in (raw,updated):
        raise ValueError("The installed dictionary is customized. Refusing an overwrite.")
    file=folder/FST
    if file.exists() and file.read_bytes()!=fst:
        raise ValueError("An unrelated pronunciation rule exists. No changes made.")
    return raw,updated,fst


def execute(action,home=TTS_HOME):
    targets=[(v,p,*inspect(p)) for v,p in files(home)]
    if action in ("apply","prepare") and not BACKUP.exists():
        write_file(BACKUP,targets[0][2])
    for voice,path,raw,updated,fst in targets:
        if action=="prepare":
            dest=WORK/voice.split(":")[1]
            for name in ("tokens.txt","phone.fst","date.fst","number.fst"):
                write_file(dest/name,(path/name).read_bytes())
            write_file(dest/LEX,updated)
            write_file(dest/FST,fst)
            path=dest
        elif action=="apply":
            # Install the dictionary first. The FST is the sole activation point.
            if inspect(path)!=(raw,updated,fst):
                raise RuntimeError("Dictionary changed during preparation")
            write_file(path/LEX,updated)
            write_file(path/FST,fst)
        elif action=="restore":
            if inspect(path)!=(raw,updated,fst):
                raise RuntimeError("Files changed during rollback")
            (path/FST).unlink(missing_ok=True)
            write_file(path/LEX,raw)
            if (path/LEX).read_bytes()!=raw or (path/FST).exists():
                raise IOError("Rollback verification failed")
            print(voice,"Original lexicon restored",BASE)
            continue
        elif action!="check":
            raise ValueError("Invalid action")
        if (path/LEX).read_bytes()!=updated or (path/FST).read_bytes()!=fst:
            raise ValueError("Different dictionary or FST")
        print(voice,len(updated)-len(raw),digest(updated),len(fst),digest(fst))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("prepare","apply","restore","check"),default="check",nargs="?")
    parser.add_argument("--tts",type=Path,default=TTS_HOME)
    args=parser.parse_args()
    execute(args.action,args.tts)
