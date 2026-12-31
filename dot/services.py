"""Opt-in online speech. Voice packs cannot supply endpoints, headers or credentials."""
from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
import io
import json
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
import uuid
import wave

GOOGLE = "https://texttospeech.googleapis.com/v1/text:synthesize"
TRANSLATE = "https://translate.google.com/translate_tts"
TRANSLATE_LANGS = frozenset("zh en ja ko de es fr it pt ru nl pl tr hi ar".split())
VOLC = "https://openspeech.bytedance.com/api/v1/tts"
SEED = "https://openspeech.bytedance.com/api/v3/tts/unidirectional/sse"
MAX_REPLY = 8*1024*1024
MAX_LINE = 2*1024*1024
FIELDS = ("google_token","google_project","volc_key","volc_app","volc_token")
NAMES = {
    "google": ("Google Cloud","Google Cloud"),
    "translate": ("Google 翻译","Google Translate"),
    "volc": ("火山引擎","Volcengine"),
    "seed": ("火山引擎 2.0","Volcengine 2.0")
}


@dataclass(frozen=True)
class Voice:
    api: str
    code: str
    zh: str
    en: str
    male: bool = False

    def metadata(self, key, order):
        return dict(kind="service",id=key,lang="zh",group="google" if self.api in ("google","translate") else "editing",
                    zh=f"云端 · {self.zh} · {NAMES[self.api][0]}",
                    en=f"Cloud · {self.en} · {NAMES[self.api][1]}",
                    f0=130 if self.male else 220, order=order)


def _catalog():
    for k in "ABCD":
        male=k in "BC"
        yield "google:wavenet_"+k.lower(), Voice("google","cmn-CN-Wavenet-"+k,
            f"普通话{'男声' if male else '女声'} {k}",f"Mandarin WaveNet {k}",male)
    for code,zh,en,male in (
            ("012","新闻男声","News anchor",True),
            ("411","影视解说小帅","Film narrator · Xiaoshuai",True),
            ("412","影视解说小美","Film narrator · Xiaomei",False),
            ("104","温柔淑女","Gentle lady",False),
            ("007","亲切女声","Friendly narrator",False),
            ("056","阳光男声","Sunny narrator",True),
            ("005","活泼女声","Lively narrator",False),
            ("033","温柔小哥","Gentle man",True)):
        yield "volc:bv"+code, Voice("volc","BV"+code+"_streaming",zh,en,male)
    for code,zh,en in (
            ("female_zhishuaiyingzi","直率英子","Candid Yingzi"),
            ("male_silang","四郎","Silang"),
            ("male_ruyaqingnian","儒雅青年","Scholarly youth"),
            ("male_qingcang","擎苍","Qingcang"),
            ("female_popo","婆婆","Grandma"),
            ("female_wenroushunv","温柔淑女","Gentle lady"),
            ("male_baqiqingshu","霸气青叔","Confident man"),
            ("male_xuanyijieshuo","悬疑解说","Mystery narrator"),
            ("male_cixingjieshuonan","磁性解说男声","Resonant narrator"),
            ("female_linxiao","林潇","Lin Xiao"),
            ("female_lingling","玲玲姐姐","Lingling"),
            ("female_chunribu","春日部姐姐","Kasukabe"),
            ("male_kailangdidi","开朗弟弟","Cheerful youth"),
            ("female_gujie","顾姐","Ms. Gu"),
            ("male_guanggaojieshuo","广告解说","Commercial narrator")):
        yield "volc:"+code, Voice("seed","zh_"+code+"_uranus_bigtts",zh,en,code.startswith("male_"))
    yield "google:translate", Voice("translate", "auto", "跟随朗读语言", "Follow reading language")
    yield "google:translate_tw", Voice("translate", "zh-TW", "台湾普通话", "Taiwan Mandarin")


CATALOG = dict(_catalog())


def is_online(key):
    return key.partition(":")[0] in ("volc","google")


def supports(key, lang):
    return (lang in TRANSLATE_LANGS if key == "google:translate"
            else key in CATALOG and lang == "zh")


class ServiceError(RuntimeError):
    """Only sanitized errors may reach the UI or a diagnostic log."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ServiceError("语音服务发生重定向，已停止。 / Speech redirect blocked.")


def _checked(values):
    if not isinstance(values,dict):
        raise ValueError("Invalid voice service settings")
    for key,value in values.items():
        if key not in FIELDS or not isinstance(value,str) or not re.fullmatch(r"[!-~]{1,8192}",value):
            raise ValueError("请粘贴不含空格的密钥。 / Enter a token without whitespace.")
        if key in ("google_project","volc_app") and not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}",value):
            raise ValueError("请检查项目编号。 / Check the project or app ID.")
    return values


def seal(values):
    if not values:
        return ""
    from .speaker import _protect
    return base64.b64encode(_protect(json.dumps(_checked(values)).encode("ascii"),True)).decode("ascii")


def unseal(blob):
    if not blob:
        return {}
    from .speaker import _protect
    try:
        if len(blob)>70000:
            raise ValueError()
        return _checked(json.loads(_protect(base64.b64decode(blob,validate=True),False)))
    except (OSError,ValueError,TypeError,binascii.Error):
        raise ServiceError("请在这台电脑上重新设置云端凭据。 / Re-enter the cloud credentials on this PC.") from None


def _request(spec,text,speed,keys):
    token=keys.get({"google":"google_token","seed":"volc_key","volc":"volc_token"}[spec.api])
    if not token or (spec.api=="volc" and not keys.get("volc_app")):
        raise ServiceError(f"请在设置的云端页配置 {NAMES[spec.api][0]}。 / Set up {NAMES[spec.api][1]} in Cloud settings.")
    reqid=str(uuid.uuid4())
    user={"uid":"mayonakavoice"}
    headers={"Content-Type":"application/json"}
    if spec.api=="google":
        url=GOOGLE
        headers["Authorization"]="Bearer "+token
        if keys.get("google_project"):
            headers["x-goog-user-project"]=keys["google_project"]
        body={"input":{"text":text},"voice":{"languageCode":"cmn-CN","name":spec.code},
              "audioConfig":{"audioEncoding":"LINEAR16","speakingRate":speed,"sampleRateHertz":24000}}
    elif spec.api=="volc":
        url=VOLC
        headers["Authorization"]="Bearer;"+token
        body={"user":user, "app":{"appid":keys["volc_app"],"token":token,"cluster":"volcano_tts"},
              "audio":{"voice_type":spec.code,"encoding":"pcm","rate":24000,"speed_ratio":speed},
              "request":{"reqid":reqid,"text":text,"operation":"query","text_type":"plain"}}
    else:
        url=SEED
        headers.update({"X-Api-Key":token,"X-Api-Resource-Id":"seed-tts-2.0","X-Api-Request-Id":reqid,
                        "Accept":"text/event-stream"})
        body={"user":user,"req_params":{"speaker":spec.code,"text":text,
              "audio_params":{"format":"pcm","sample_rate":24000,"speech_rate":round((speed-1)*100)}}}
    data=json.dumps(body,ensure_ascii=False,allow_nan=False).encode("utf-8")
    return urllib.request.Request(url,data,headers,method="POST")


def _response(stream,api,stop):
    if api=="seed":
        blocks=bytearray()
        budget=MAX_REPLY
        while budget>0:
            if stop and stop.is_set():
                return b""
            line=stream.readline(min(MAX_LINE,budget)+1)
            if not line or len(line)>min(MAX_LINE,budget):
                break
            budget-=len(line)
            if not line.startswith(b"data:"):
                continue
            doc=json.loads(line[5:])
            code=doc.get("code")
            if code==20000000:
                return bytes(blocks)
            if code!=0:
                raise ValueError("Cloud speech request was rejected")
            if doc.get("data"):
                blocks.extend(base64.b64decode(doc["data"],validate=True))
        raise ValueError("Incomplete streamed reply")
    body=stream.read(MAX_REPLY+1)
    if len(body)>MAX_REPLY:
        raise ValueError("Oversized reply")
    doc=json.loads(body)
    if api=="google":
        return base64.b64decode(doc["audioContent"],validate=True)
    if doc.get("code")!=3000:
        raise ValueError("Cloud speech request was rejected")
    return base64.b64decode(doc["data"],validate=True)


def decode(raw,api):
    import numpy as np
    if api=="google" or raw.startswith(b"RIFF"):
        with wave.open(io.BytesIO(raw),"rb") as f:
            if (f.getnchannels(),f.getsampwidth(),f.getframerate())!=(1,2,24000):
                raise ValueError("Unexpected speech format")
            raw=f.readframes(min(f.getnframes(),24000*100+1))
    if len(raw)<480 or len(raw)>2*24000*100 or len(raw)%2:
        raise ValueError("Invalid speech length")
    y=np.frombuffer(raw,"<i2").astype(np.float32)/32768.
    if float(np.max(np.abs(y)))<.001:
        raise ValueError("Silent response")
    return y,24000


def _translate_audio(spec, part, lang, speed, stop):
    # Fixed public speech endpoint. Never pass Google Cloud/Volc credentials,
    # user cookies or a caller-supplied URL. Only explicitly selected playback.
    import numpy as np
    import miniaudio
    if len(part) > 200 or lang not in TRANSLATE_LANGS:
        raise ValueError("Unsupported language or sentence")
    code = spec.code if spec.code != "auto" else "zh-CN" if lang == "zh" else lang
    url = TRANSLATE+"?"+urllib.parse.urlencode(dict(ie="UTF-8", client="gtx", tl=code, q=part))
    request = urllib.request.Request(url, headers={"Accept":"audio/mpeg","Cache-Control":"no-store"})
    with urllib.request.build_opener(_NoRedirect()).open(request,timeout=10) as response:
        if response.headers.get_content_type() not in ("audio/mpeg", "audio/mp3"):
            raise ValueError("Not audio")
        buf = response.read(1_500_001)
    if stop and stop.is_set():
        return None
    if not 256 <= len(buf) <= 1_500_000 or not buf.startswith((b"ID3", b"\xff")):
        raise ValueError("Invalid speech response")
    pcm = bytearray()
    try:
        for block in miniaudio.stream_memory(buf, output_format=miniaudio.SampleFormat.SIGNED16,
                                             nchannels=1, sample_rate=24000, frames_to_read=4096):
            if stop and stop.is_set():
                return None
            pcm.extend(block.tobytes())
            if len(pcm) > 60*48000:
                raise ValueError("Too long")
    except miniaudio.DecodeError:
        raise ValueError("Bad audio") from None
    y, rate = decode(pcm, "translate")
    from .engines import trim
    y = trim(y, rate)
    if abs(speed-1.) >= .01 and len(y) >= rate*.25:
        import parselmouth as pm
        try:
            result = pm.praat.call(pm.Sound(y, sampling_frequency=rate), "Lengthen (overlap-add)",
                                   70., 590., 1./min(1.55, max(.68, speed)))
            samples = result.values[0].astype(np.float32)
            if np.isfinite(samples).all() and .54 <= len(samples)/len(y) <= 1.7:
                y = samples
        except pm.PraatError:
            pass
    return y, rate


def speak(cfg,part,key,speed,stop=None,*,lang="zh"):
    if not cfg.cloud_voices or cfg.voice!=key or key not in CATALOG:
        raise ServiceError("未启用此云端音色。 / This cloud voice is disabled.")
    if not part.strip() or len(part.encode("utf-8"))>1024:
        raise ServiceError("请缩短朗读文本。 / Shorten the spoken text.")
    spec=CATALOG[key]
    try:
        if not supports(key, lang):
            raise ValueError("Unsupported voice language")
        if stop and stop.is_set():
            return None
        if spec.api == "translate":
            return _translate_audio(spec, part, lang, speed, stop)
        request=_request(spec,part,max(.68,min(1.55,speed)),unseal(cfg.cloud_keys))
        if stop and stop.is_set():
            return None
        opener=urllib.request.build_opener(_NoRedirect())
        with opener.open(request,timeout=10) as stream:
            raw=_response(stream,spec.api,stop)
        if stop and stop.is_set():
            return None
        return decode(raw,spec.api)
    except ServiceError:
        raise
    except urllib.error.HTTPError as error:
        error.close()
        raise ServiceError(f"云端朗读失败，请检查权限和额度。 / Check cloud access and quota (HTTP {error.code}).") from None
    except (socket.timeout,OSError):
        raise ServiceError("未能连接语音服务。 / Could not reach the speech service.") from None
    except (KeyError,AttributeError,TypeError,ValueError,EOFError,binascii.Error,wave.Error):
        raise ServiceError("未收到有效语音，请检查音色权限。 / Invalid audio. Check access to this voice.") from None
