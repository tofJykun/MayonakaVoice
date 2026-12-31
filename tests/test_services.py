"""Voice services use simulated responses only. No account or network is needed."""
import base64
import io
import json
import sys
import threading
import wave
from types import SimpleNamespace
import pytest

from dot import services as svc, voicepack as vp, settings
from dot.speech_text import speech_plan

PCM=b"\x04\x10"*500
EXAMPLE={"google_token":"sample-google","google_project":"sample-project",
         "volc_app":"1234","volc_token":"sample-app","volc_key":"sample-api"}


def b64(data):
    return base64.b64encode(data).decode("ascii")


def test_catalog_is_fixed_hidden_and_drop_in(tmp_path,monkeypatch):
    monkeypatch.setattr(settings,"TTS_HOME",tmp_path)
    (tmp_path/"voma-v1.json").write_text("{}")
    for n,(key,spec) in enumerate(svc.CATALOG.items()):
        metadata=spec.metadata(key,n)
        vp.write(vp.folder(tmp_path)/f"{n}.voma",metadata)
    assert not settings.voices() and set(settings.voices(services=True))==set(svc.CATALOG)
    assert settings.default_voice()==settings.DEFAULT_VOICE
    for extra in ({"endpoint":"https://example.invalid/"},{"zh":"离线"},{"id":"volc:unknown"}):
        with pytest.raises(ValueError):
            vp.write(vp.folder(tmp_path)/"bad.voma",metadata|extra)
    assert "云端" in next(iter(settings.voices(services=True).values()))


@pytest.mark.skipif(sys.platform!="win32",reason="Windows user protection")
def test_dpapi_protected_settings_only(tmp_path):
    sealed=svc.seal(EXAMPLE)
    cfg=settings.Settings(cloud_keys=sealed)
    dest=tmp_path/"settings.json"
    cfg.save(dest)
    assert "sample-api" not in dest.read_text() and sealed not in repr(cfg)
    assert svc.unseal(settings.Settings.read(dest).cloud_keys)==EXAMPLE
    with pytest.raises(svc.ServiceError):
        svc.unseal("not a credential!")
    with pytest.raises(ValueError):
        svc.seal({"google_token":"bad\nheader"})
    assert not svc.seal({}) and svc.unseal("")=={}


def test_disabled_and_mismatched_selection_do_not_send(monkeypatch):
    monkeypatch.setattr(svc.urllib.request,"build_opener",lambda *a: pytest.fail("No network permitted"))
    cfg=settings.Settings(voice="google:wavenet_a")
    with pytest.raises(svc.ServiceError):
        svc.speak(cfg,"hello",cfg.voice,1)
    cfg.cloud_voices=True
    with pytest.raises(svc.ServiceError):
        svc.speak(cfg,"hello","volc:bv012",1)
    with pytest.raises(svc.ServiceError):
        svc.speak(cfg,"hello",cfg.voice,1)
    with pytest.raises(svc.ServiceError):
        svc._NoRedirect().redirect_request(None,None,302,"",None,"https://example.invalid")
    assert speech_plan("天气怎么样？",cfg.voice,cross=True)==[("天气怎么样？",cfg.voice,"zh")]
    for lang,text in (("en","Hello there."),("ja","こんにちは。"),("ko","안녕하세요.")):
        pieces=speech_plan(text,cfg.voice,cross=True,preferred=lang)
        assert pieces and all(not svc.is_online(k) and l==lang for _,k,l in pieces)


@pytest.mark.parametrize("key,endpoint",[
    ("google:wavenet_a",svc.GOOGLE),("volc:bv012",svc.VOLC),("volc:male_silang",svc.SEED)])
def test_body_and_samples(monkeypatch,key,endpoint):
    requests=[]
    def mock(req,timeout):
        assert req.full_url==endpoint and req.method=="POST" and 0<timeout<=10
        requests.append(req)
        doc=json.loads(req.data)
        assert "不要发送" not in req.data.decode() and "sample-google" not in req.data.decode()
        if endpoint==svc.GOOGLE:
            assert req.get_header("Authorization")=="Bearer sample-google"
            assert req.get_header("X-goog-user-project")=="sample-project"
            assert doc["input"]=={"text":"你好"} and doc["voice"]["name"]=="cmn-CN-Wavenet-A"
            audio=io.BytesIO()
            with wave.open(audio,"wb") as w:
                w.setparams((1,2,24000,0,"NONE",""))
                w.writeframes(PCM)
            return io.BytesIO(json.dumps({"audioContent":b64(audio.getvalue())}).encode())
        if endpoint==svc.VOLC:
            assert req.get_header("Authorization")=="Bearer;sample-app"
            assert doc["audio"]["voice_type"]=="BV012_streaming"
            assert doc["request"]["text"]=="你好" and doc["app"]["appid"]=="1234"
            return io.BytesIO(json.dumps({"code":3000,"data":b64(PCM)}).encode())
        assert req.get_header("X-api-key")=="sample-api"
        assert doc["req_params"]["audio_params"]["speech_rate"]==8
        assert doc["req_params"]["speaker"]=="zh_male_silang_uranus_bigtts"
        events=[{"code":0,"data":b64(part)} for part in (PCM[:400],PCM[400:])]
        events.append({"code":20000000,"data":None})
        return io.BytesIO(b"".join(b"event: 352\ndata: "+json.dumps(x).encode()+b"\n\n" for x in events))
    cfg=settings.Settings(voice=key,cloud_voices=True,glossary={"不要发送":"其他内容"})
    monkeypatch.setattr(svc,"unseal",lambda value:EXAMPLE)
    monkeypatch.setattr(svc.urllib.request,"build_opener",lambda *a: SimpleNamespace(open=mock))
    samples,rate=svc.speak(cfg,"你好",key,1.08)
    assert len(samples)==500 and rate==24000 and (samples>0).all()
    ev=threading.Event()
    ev.set()
    assert svc.speak(cfg,"你好",key,1.08,ev) is None
    assert len(requests)==1


def test_reject_broken_and_abnormally_large_replies():
    with pytest.raises(ValueError):
        svc._response(io.BytesIO(b"data: {\"code\":0}\n"),"seed",None)
    with pytest.raises(ValueError):
        svc._response(io.BytesIO(b"x"*(svc.MAX_LINE+9)),"seed",None)
    with pytest.raises(ValueError):
        svc._response(io.BytesIO(b'{"code":401,"data":""}'),"volc",None)
    with pytest.raises(ValueError):
        svc.decode(bytes(2000),"volc")
    with pytest.raises(ValueError):
        svc.decode(PCM+b"x","volc")


def test_service_errors_are_sanitized(monkeypatch):
    cfg=settings.Settings(voice="volc:bv012",cloud_voices=True)
    monkeypatch.setattr(svc,"unseal",lambda value:EXAMPLE)
    def fail(*a,**kw):
        raise svc.urllib.error.HTTPError(svc.VOLC,401,"sample-api",None,None)
    monkeypatch.setattr(svc.urllib.request,"build_opener",lambda *a:SimpleNamespace(open=fail))
    with pytest.raises(svc.ServiceError) as err:
        svc.speak(cfg,"private",cfg.voice,1.)
    assert "401" in str(err.value)
    assert "sample-api" not in str(err.value) and "private" not in str(err.value)


def test_translate_is_explicit_per_language_and_uses_no_credentials(monkeypatch):
    from email.message import Message
    from urllib.parse import urlsplit, parse_qs
    import array
    import miniaudio
    requested = []
    def send(req,timeout):
        requested.append(req)
        result = io.BytesIO(b"ID3"+bytes(900))
        result.headers = Message()
        result.headers["Content-Type"] = "audio/mpeg"
        return result
    monkeypatch.setattr(svc.urllib.request, "build_opener", lambda *a: SimpleNamespace(open=send))
    monkeypatch.setattr(svc, "unseal", lambda value: pytest.fail("Translation must not read API credentials"))
    monkeypatch.setattr(miniaudio, "stream_memory", lambda buf,**kw: [array.array("h", [16000,-8000]*4000)])
    cfg=settings.Settings(voice="google:translate")
    with pytest.raises(svc.ServiceError):
        svc.speak(cfg,"你好",cfg.voice,1.)
    assert not requested
    cfg.cloud_voices=True
    for lang,phrase in [("zh","我选择这一句。"),("en","Hello world."),("ja","こんにちは。"),("ko","안녕하세요.")]:
        pieces=speech_plan(phrase,cfg.voice,cross=True,preferred=lang)
        assert pieces==[(phrase,cfg.voice,lang)]
        y,rate=svc.speak(cfg,phrase,cfg.voice,1.,lang=lang)
        assert rate==24000 and len(y)>1000
        req=requested[-1]
        url=urlsplit(req.full_url)
        assert url.hostname=="translate.google.com" and req.get_header("Authorization") is None
        assert parse_qs(url.query)["tl"]==["zh-CN" if lang=="zh" else lang]
        assert parse_qs(url.query)["q"]==[phrase]
    for lang in ("yue","not_a_language"):
        with pytest.raises(svc.ServiceError):
            svc.speak(cfg,"你好",cfg.voice,1.,lang=lang)
    assert len(requested)==4 and not svc.supports("google:translate_tw","en")
    assert not svc.is_online(speech_plan("好嘢。",cfg.voice,preferred="yue")[0][1])


def test_imported_native_cues_need_the_correct_language_assets(tmp_path, monkeypatch):
    from dot import library

    def voice(home, key):
        return SimpleNamespace(meta={"lang":key.partition(":")[-1]})
    monkeypatch.setattr(library.voicepack,"get",voice)
    assert library.preview_language("profile:en", tmp_path)=="en"
    assert library.preview_language("profile:ja", tmp_path)=="zh"
    for lang,asset in (("ja","piper-plus/base.onnx"),("ko","laura/model.onnx")):
        file=tmp_path/asset
        file.parent.mkdir()
        file.touch()
        assert library.preview_language("profile:"+lang, tmp_path)==lang
        assert library.preview_language("profile:"+lang, tmp_path,False)=="zh"
