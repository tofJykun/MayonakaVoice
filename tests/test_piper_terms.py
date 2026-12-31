"""No installed voices, compiler, model activity or external writes required."""
import math
import string
import struct

import pytest

from tools import piper_terms as terms


def parse_fst(blob):
    header=struct.Struct("<Ii6si8siiQqqq")
    assert header.unpack_from(blob)==(0x7eb2fdd6,6,b"vector",8,b"standard",2,0,3,0,53,0)
    offset=header.size
    states=[]
    for state in range(53):
        weight,arcs=struct.unpack_from("<fq",blob,offset)
        offset+=12
        assert weight==(0 if not state else math.inf)
        assert arcs==(255 if not state else 1)
        transitions={}
        for _ in range(arcs):
            label,out,cost,dest=struct.unpack_from("<iifi",blob,offset)
            offset+=16
            assert cost==0 and 0<=dest<53 and 1<=out<=255
            assert label not in transitions and bool(label)==(state==0)
            transitions[label]=(out,dest)
        states.append(transitions)
    assert offset==len(blob)
    return states


def run(states,raw):
    state=0
    result=bytearray()
    for label in raw:
        for _ in range(3):
            out,state=states[state][label]
            result.append(out)
            if not state:
                break
            label=0
        assert not state
    return bytes(result)


def test_rule_serialization_maps_only_ascii_letters():
    states=parse_fst(terms.alphabet_fst())
    raw=bytes(range(1,256))
    expected=b"".join(terms.fullwidth(chr(i)).encode() if chr(i) in string.ascii_letters
                      else bytes([i]) for i in raw)
    assert run(states,raw)==expected
    assert len(terms.alphabet_fst())<6*1024


@pytest.mark.parametrize("text",[
    "周三上午九点，把三除以四。","０．５ 和 ½，三的平方根！", "音声と音楽。안녕하세요!","📁 打开文档？", "中文…— \n",
])
def test_non_latin_and_utf8_are_unchanged(text):
    assert run(parse_fst(terms.alphabet_fst()),text.encode())==text.encode()


def test_letter_coverage_and_case():
    states=parse_fst(terms.alphabet_fst())
    assert len(terms.LETTERS)==26
    assert run(states,b"Python PDF XqZ").decode()=="ｐｙｔｈｏｎ ｐｄｆ ｘｑｚ"
    for key in (*terms.TERMS,*string.ascii_lowercase):
        assert run(states,key.upper().encode())==run(states,key.encode())==terms.fullwidth(key).encode()


@pytest.mark.parametrize("bad",["","开","../bad","x2","hyphen-name","a"*11])
def test_unusable_term_rejected(bad):
    with pytest.raises(ValueError):
        terms.fullwidth(bad)


def test_mandarin_phones_and_rejection():
    phones=set("p ai 4 _ s en 1 Ø".split())
    assert terms.phones("pai4 sen1",phones)=="p ai 4 _ s en 1 _"
    assert terms.phones("ai4",phones)=="Ø ai 4 _"
    for bad in ("", "yi4","pai", "pai0", "sen1 extra"):
        with pytest.raises(ValueError):
            terms.phones(bad,phones)


def local_trees(tmp_path,monkeypatch):
    home=tmp_path/"发音 测试"
    original="一 y i 1 _\n".encode()
    monkeypatch.setattr(terms,"BASE",terms.digest(original))
    monkeypatch.setattr(terms,"BACKUP",tmp_path/"saved"/"original.txt")
    monkeypatch.setattr(terms,"WORK",tmp_path/"preview")
    tokens=("Ø _ 1 2 3 4 5 b p m f d t n l g k h j q x zh ch sh r z c s y w "
            "a o e ai ei ao ou an en ang eng ong i ia ie iao iu ian in iang ing iong "
            "u ua uo uai ui uan un uang ueng v ve van vn er ue").split()
    folders=[terms.library.voice_path(home,key) for key in terms.VOICES]
    for path in folders:
        path.mkdir(parents=True)
        (path/terms.LEX).write_bytes(original)
        (path/"tokens.txt").write_bytes("".join(f"{s} {n}\n" for n,s in enumerate(tokens)).encode())
        for file in ("phone.fst","date.fst","number.fst"):
            (path/file).write_bytes(b"keep")
    return home,folders,original


def test_round_trip_preserves_original(tmp_path,monkeypatch):
    home,folders,original=local_trees(tmp_path,monkeypatch)
    terms.execute("prepare",home)
    assert not (folders[0]/terms.FST).exists() and terms.BACKUP.read_bytes()==original
    for _ in range(2):
        terms.execute("apply",home)
        terms.execute("check",home)
        for folder in folders:
            raw=(folder/terms.LEX).read_bytes()
            assert raw.startswith(original) and len(raw)-len(original)<8192
            assert "ｐｙｔｈｏｎ p ai 4 _ s en 1 _" in raw.decode()
            assert len(raw.decode().splitlines())==1+26+len(terms.TERMS)
            assert (folder/"date.fst").read_bytes()==b"keep"
    terms.execute("restore",home)
    for folder in folders:
        assert (folder/terms.LEX).read_bytes()==original
        assert not (folder/terms.FST).exists()
        assert not list(folder.glob("*.partial"))


def test_copied_install_check_needs_no_build_cache(tmp_path,monkeypatch):
    home,folders,original=local_trees(tmp_path,monkeypatch)
    terms.execute("apply",home)
    monkeypatch.setattr(terms,"BACKUP",tmp_path/"other-computer"/"upstream.txt")
    terms.execute("check",home)
    assert not terms.BACKUP.exists()
    terms.execute("restore",home)
    assert all((f/terms.LEX).read_bytes()==original for f in folders)


@pytest.mark.parametrize("file",[terms.FST,terms.LEX])
def test_custom_resources_leave_both_folders_untouched(tmp_path,monkeypatch,file):
    home,folders,original=local_trees(tmp_path,monkeypatch)
    (folders[-1]/file).write_bytes(b"custom")
    for action in ("apply","restore"):
        with pytest.raises(ValueError):
            terms.execute(action,home)
    assert (folders[-1]/file).read_bytes()==b"custom"
    assert (folders[0]/terms.LEX).read_bytes()==original
    assert not (folders[0]/terms.FST).exists()
