"""VOMA Speech 1. Cue scope, native frame controls, abstentions and streaming."""
import threading
from types import SimpleNamespace
import numpy as np
import pytest

from dot import delivery, phrasing, word_focus, bertvoice, semantic
from dot.controller import Controller
from dot.settings import Settings
from dot.speech_text import WordCosts, for_speech

BODY = "这句话值得想一想。"
FIRST = "[[v]]这句话|*值得*想一想。"
SECOND = "[[tone=warm]][[v:slow]]先算四分之三||再取平方根。"


def plan(answer,*,flow=False,taught=True,voice="kokoro:3",**opts):
    cfg=Settings(voice=voice,phrase_flow=flow,full=True,**opts)
    cfg._chat_cues=taught
    text,tag=delivery.spoken_reply(answer,cfg)
    return list(delivery.phrases(text,cfg,tag=tag,fast=False,guide=delivery.read_guide(answer,cfg)))


def test_taught_chat_plays_only_explicit_cues():
    assert plan(BODY,taught=True)==plan(BODY,taught=False)
    assert plan(FIRST,taught=False)==plan(BODY,taught=False)
    assert plan(FIRST)==plan(FIRST,taught=False,flow=True)
    assert plan(FIRST)[0][3].focus==(3,5)
    assert plan(FIRST,tone="calm")[0][3].focus is None
    assert plan(FIRST,prosody=False)[0][3].focus is None
    assert plan(FIRST,habits=True)[0][3].focus is None
    assert plan(FIRST,voice="bvp:local")[0][3].focus==(3,5)


def test_compact_sequence_has_per_sentence_scope_and_keeps_body():
    raw=FIRST+SECOND+"[[v]]*小李*明天去上海。然后回家。"
    assert delivery.style_tag(raw)[1]==BODY+"先算四分之三再取平方根。小李明天去上海。然后回家。"
    parts=plan(raw)
    assert [p[0] for p in parts]==[BODY,"先算四分之三","再取平方根。","小李明天去上海。","然后回家。"]
    assert [p[3].focus for p in parts]==[(3,5),None,None,(0,2),None]
    assert [p[3].boundary_ms for p in parts]==[0,145,0,0,0]
    assert parts[1][3].name==parts[2][3].name=="warm"
    assert parts[1][3].rate==pytest.approx(.95*.92)
    assert parts[3][3].rate==1
    assert delivery.early_phrase(raw)==delivery.complete_opening(raw)==BODY
    for i in range(len(FIRST)):
        assert not delivery.early_phrase(raw[:i])
        assert not delivery.complete_opening(raw[:i])
    for i in range(len(FIRST),len(FIRST+SECOND)):
        assert "[[" not in delivery.style_tag(raw[:i],partial=True)[1]


def test_streamed_rest_keeps_second_intent_only():
    cfg=Settings(voice="kokoro:3",phrase_flow=True)
    job=SimpleNamespace(settings=cfg,lead=BODY,language="zh",final_ready=threading.Event(),
                        final_text=FIRST+SECOND,stop=threading.Event())
    job.final_ready.set()
    ctrl=SimpleNamespace(gpu=False,send_event=lambda *a:None)
    pieces=list(Controller._playback_parts(ctrl,job,FIRST))
    assert [p[3].name for p in pieces]==["neutral","warm","warm"]
    assert [p[3].boundary_ms for p in pieces]==[0,145,0]


@pytest.mark.parametrize("text",["[[v]]这句话*值得想一想。","[[v]]这句话|||值得想一想。",
                                  "[[v]]这句话**值得想一想。","[[v]]这句话值||得想一想。"])
def test_broken_markup_or_illegal_word_split_cannot_insert_a_pause(text):
    parts=plan(text,flow=True)
    assert len(parts)==1 and parts[0][0]==BODY
    assert parts[0][3].focus is None and not parts[0][3].boundary_ms


def test_repeated_words_and_english_word_edges():
    assert plan("[[v]]今天的事*今天*做完。")[0][3].focus==(4,6)
    assert plan("[[v]]*今天*的事今天做完。")[0][3].focus==(0,2)
    assert plan("[[v]]We need *four* steel brackets.")[0][3].focus==(8,12)
    assert plan("[[v]]We need f*our* steel brackets.")[0][3].focus is None
    assert plan("[[v]]Please confirm|| the meeting time.")[0][3].boundary_ms==145
    assert all(not d.boundary_ms for _,_,_,d,_ in plan("[[v]]We|| need four steel brackets."))


def test_unmarked_text_research_notation_and_code():
    for value in ("a|b", "some *emphasis* here", "~~~\n[[v]]x * y\n~~~", "A ~ B", "读法是 [[v]]原文。"):
        assert delivery.style_tag(value)==("",value)
    for formula in (r"\sqrt{3}/4",r"\sqrt{3/4}",r"\frac12",r"\sqrt3",r"$x^2$",r"\[a+b\]","∫f(x)"):
        assert for_speech(formula)=="公式请看屏幕。"
        assert not delivery.early_phrase(formula+"。")
    assert for_speech(r"先算四分之三，再取平方根。公式是 \sqrt{3/4}。")=="先算四分之三,再取平方根。"
    assert "3" in for_speech("It costs $3 plus $5.")
    assert "秘密" not in delivery.spoken_reply("[[read=秘密",Settings())[0]


def meta():
    return dict(kind="gsv",speech_alignment=dict(phrasing.ALIGNMENT),
                speech_protocol=dict(version=1,languages=["zh"],features=["groups","focus"]))


@pytest.mark.parametrize("key,bad",[("version",True),("head",False),("head",1),("unit","word"),
                                   ("hop",640.),("hop",320),("output","all"),("extra",1)])
def test_alignment_descriptor_is_strict(key,bad):
    obj=meta()
    assert phrasing.speech_protocol(obj).aligned
    obj["speech_alignment"][key]=bad
    with pytest.raises(ValueError):
        phrasing.speech_protocol(obj)


def test_attention_path_is_optional_mono_local_and_single_pass():
    phones=[1]*17
    weights=np.zeros((1,80,17),dtype=np.float32)
    weights[0,np.arange(80),np.arange(80)//10*2]=1.
    x=np.linspace(.1,.4,51200,dtype=np.float32)
    calls=[]
    class Engine:
        def run(self,names,data):
            calls.append(names)
            return [x,weights] if len(names)==2 else [x]
    def render(engine,focus):
        return semantic.waveform(engine,list(range(40)),phones,np.random.default_rng(42),
                                 aligned=True,focus=focus,spoken=BODY[:-1]+".")
    plain=render(Engine(),None)
    out=render(Engine(),(3,5))
    diff=np.flatnonzero(out!=plain)
    assert diff[0]>30*640 and diff[-1]<50*640 and np.max(out/plain)==pytest.approx(1.06,abs=1e-5)
    legacy=Engine()
    legacy.outputs=(b"waveform",)
    assert np.array_equal(render(legacy,(3,5)),plain)
    assert calls==[["waveform"],["waveform","phone_attention"],["waveform"]]
    for bad in (weights.astype(np.float64),weights[:,:,1:],weights*0,weights+np.nan,
                np.full_like(weights,1/17),weights[:,::-1]):
        assert word_focus.emphasize(x,bad,BODY[:-1]+".",(3,5),1060) is x
    silent=x.copy()
    silent[31*640:47*640]=0
    assert word_focus.emphasize(silent,weights,BODY[:-1]+".",(3,5),1060) is silent


def test_stock_timing_requires_exact_tokens_and_has_local_support():
    x=np.full(40000,.2,np.float32)
    tokens=["We"," need"," four"," steel"," bracket","s","."]
    times=[0.,.18,.42,.72,1.02,1.32,1.44]
    def accent(t,s):
        return word_focus.timed_focus(x,24000,"We need four steel brackets.",(8,12),t,s)
    changed=accent(tokens,times)
    diff=np.flatnonzero(changed!=x)
    assert .44<diff[0]/24000<diff[-1]/24000<.71
    assert accent(tokens[:-2],times) is x
    assert accent(["I",*tokens[1:]],times) is x
    assert accent(tokens,[0.]*7) is x
    assert accent(tokens,[*times[:-1],np.nan]) is x


def test_duration_changes_leave_every_original_latent_frame_intact():
    x=np.zeros((1,385,9),np.float32)
    x[:,-1]=np.log(9.75)
    def expanded(nuclei,intervals):
        return bertvoice.expand(x,1.08,np.random.default_rng(17),nuclei=nuclei,intervals=intervals)
    original=expanded((),[])
    intervals=[]
    modified=expanded((3,7),intervals)
    assert intervals==[(30*512,41*512),(71*512,82*512)]
    assert np.array_equal(np.delete(modified,[35,76],axis=2),original)
    assert np.array_equal(expanded((0,2,4,8),[]),original)
    assert expanded((1,3,5,7),[]).shape[-1]==original.shape[-1]+4


def test_exact_english_focus_excludes_blanks_suffixes_and_unknowns():
    units=[("We",0,2),("need",2,5),("four",5,8),(".",8,9)]
    phones=np.zeros((1,19),np.int64)
    phones[0,13]=42
    fn=lambda text,focus: bertvoice._nuclei(text,"en",units,phones,focus,{"AO1":42})
    assert fn("We need four.",(8,12))==(13,)
    for text,span in (("We need four.",(9,12)),("We need 4.",(8,9)),("We need more.",(8,12))):
        assert fn(text,span)==()


def test_lexicon_suffixes_preserve_frequencies_and_are_narrow():
    words=WordCosts(["研究 100 vn","报告 200 n","学习 20 v","研究 50 vn","一 3 n"])
    assert words.get("研究")==pytest.approx(np.log(60_000_000/50))
    assert words.get("研究",pos=True)=="V" and words.get("报告",pos=True)=="N"
    assert words.get("学习",pos=True) is None and words.get("一",pos=True) is None
    assert list(phrasing._object_bonds("把他的研究报告",words,{1,2,3,5,7}))==[5]
    assert not list(phrasing._object_bonds("他的研究报告",words,{1,2,4,6}))
    assert list(phrasing._object_bonds("先弄明白",words,{1,2,4}))==[2]


def test_repeated_time_adjuncts_do_not_force_all_repeated_words_apart():
    for text in ("今天的事今天做完","明天的事明天再说","今年的账今年结清"):
        assert phrasing._cuts(text,(),semantic=True)==[4,len(text)]
        assert phrasing._cuts(text,(),semantic=True,protected=(4,))==[len(text)]
        assert phrasing._cuts(text,(),semantic=False)==[len(text)]
    for text in ("自己的事自己做完","老师的话老师自己解释","你们的书你们收好","我想一想再说"):
        assert phrasing._cuts(text,(),semantic=True)==[len(text)]
    assert [p[0] for p in plan("[[v]]今天的事|*今天*做完。",voice="gsv:local")]==["今天的事","今天做完。"]


def test_english_focus_alone_never_merges_unrelated_clauses():
    spoken="Nora mailed the draft on Monday."
    for key in ("bvp:local","kokoro:3"):
        baseline=[p[0] for p in plan(spoken,voice=key)]
        for target in ("Nora","Monday"):
            parts=plan("[[v]]"+spoken.replace(target,"*"+target+"*"),voice=key)
            assert [p[0] for p in parts]==baseline
            assert [p[slice(*d.focus)] for p,_,_,d,_ in parts if d.focus]==[target]
