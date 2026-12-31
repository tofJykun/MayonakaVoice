"""Last-resort local speech output. Return PCM to the normal player, never to a default endpoint."""
from __future__ import annotations

import ctypes as c
from functools import lru_cache
import math
from pathlib import Path
import sys

import numpy as np

RATE = 22050
# Only ask SAPI for a matching, installed Microsoft desktop voice. Do not have a
# voice read an unrelated script if its language pack is missing.
LANGUAGES = {
    "zh": (0x804, 0x404), "en": (0x409, 0x809, 0xC09, 0x1009), "yue": (0xC04,),
    "ja": (0x411,), "ko": (0x412,), "de": (0x407,), "fr": (0x40C, 0xC0C),
    "es": (0xC0A, 0x80A), "it": (0x410,), "pt": (0x416, 0x816), "ru": (0x419,),
    "nl": (0x413,), "pl": (0x415,), "tr": (0x41F,), "vi": (0x42A,),
    "hi": (0x439,), "ar": (0x401,), "th": (0x41E,), "id": (0x421,),
}
_CANCELLED = 0x800704C7
_NOT_FOUND = 0x80070490


class Unavailable(RuntimeError):
    """No matching local system synthesizer, or Windows could not produce PCM."""


@lru_cache(maxsize=1)
def _load():
    if sys.platform != "win32":
        raise Unavailable("Windows speech unavailable")
    folder = Path(sys._MEIPASS) if hasattr(sys, "_MEIPASS") else Path(__file__).resolve().parents[1] / ".work"
    callback = c.WINFUNCTYPE(c.c_int)
    try:
        lib = c.WinDLL(str(folder / "native/MayonakaSpeech.dll"))
        render = lib.mv_speech
    except (AttributeError, OSError) as exc:
        raise Unavailable("Missing Windows speech adapter") from exc
    render.argtypes = [c.c_wchar_p, c.c_ushort, c.c_long, c.c_void_p, c.c_ulong,
                       c.POINTER(c.c_ulong), callback]
    render.restype = c.c_long
    return render, callback


def render(text, lang, speed, stopped):
    text = text.strip()
    locales = LANGUAGES.get(lang, ())
    if not locales or not text or "\0" in text or len(text.encode("utf-16-le")) > 512:
        raise Unavailable("Unsupported phrase or language")
    if stopped.is_set():
        raise InterruptedError("Stopped")
    speak, callback = _load()
    rate = max(-6, min(6, round(7 * math.log2(max(.3, speed)))))
    frames = c.c_ulong()
    pcm = np.empty(RATE * 90, dtype=np.int16)
    cancelled = callback(stopped.is_set)
    for locale in locales:
        hr = speak(text, locale, rate, pcm.ctypes.data, pcm.size, c.byref(frames), cancelled) & 0xFFFFFFFF
        if hr == _CANCELLED or stopped.is_set():
            raise InterruptedError("Stopped")
        if hr == _NOT_FOUND:
            continue
        if hr or not 0 < frames.value <= pcm.size:
            raise Unavailable(f"Windows speech error 0x{hr:08X}")
        wave = pcm[:frames.value].astype(np.float32) / 32768
        if not np.any(wave):
            raise Unavailable("Windows speech was silent")
        return wave, RATE
    raise Unavailable("No local Microsoft voice for this language")
