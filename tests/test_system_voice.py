"""Windows speech fallback. No COM registration, hardware or network required."""
import ctypes
import threading
import numpy as np
import pytest

from dot import system_voice


@pytest.mark.parametrize("text,lang", [("", "zh"), ("字" * 257, "zh"), ("😀" * 129,"en"),
                                        ("a\0b","en"), ("hello", "unknown")])
def test_unreadable_or_unmatched_input_never_opens_a_voice(text, lang, monkeypatch):
    monkeypatch.setattr(system_voice,"_load",lambda:pytest.fail("Unexpected system access"))
    with pytest.raises(system_voice.Unavailable):
        system_voice.render(text,lang,1,threading.Event())


def test_stop_before_and_during_render(monkeypatch):
    stop = threading.Event()
    calls = []
    def voice(text, locale, rate, address, count, frames, cancelled):
        calls.append(locale)
        stop.set()
        assert cancelled()
        return system_voice._CANCELLED
    monkeypatch.setattr(system_voice, "_load", lambda: (voice, lambda cb: cb))
    stop.set()
    with pytest.raises(InterruptedError):
        system_voice.render("停", "zh", 1, stop)
    assert not calls
    stop.clear()
    with pytest.raises(InterruptedError):
        system_voice.render("停","zh",1,stop)
    assert calls == [0x804]


def test_fallback_only_uses_the_matching_language_and_copies_pcm(monkeypatch):
    calls = []
    def voice(text, locale, rate, address, count, frames, cancelled):
        calls.append(locale)
        assert rate == 6 and not cancelled()
        if len(calls)==1:
            return system_voice._NOT_FOUND
        ctypes.cast(frames,ctypes.POINTER(ctypes.c_ulong))[0] = 3
        (ctypes.c_short * 3).from_address(address)[:] = [-32768, 0, 16384]
        return 0
    monkeypatch.setattr(system_voice, "_load", lambda: (voice, lambda cb: cb))
    wave, hz = system_voice.render("中文","zh",9,threading.Event())
    assert calls == [0x804,0x404] and hz == 22050
    assert wave.dtype == np.float32
    np.testing.assert_array_equal(wave, [-1.,0.,.5])


@pytest.mark.parametrize("hr,size",[(0,0), (0,-1), (0,3), (0x80004005,0),
                                     (system_voice._NOT_FOUND,0)])
def test_bad_streams_and_missing_voices_are_reported(monkeypatch,hr,size):
    def voice(text, locale, rate, address, count, frames, cancelled):
        ctypes.cast(frames,ctypes.POINTER(ctypes.c_ulong))[0] = size
        ctypes.memset(address,0,6)
        return hr
    monkeypatch.setattr(system_voice,"_load",lambda: (voice,lambda cb:cb))
    with pytest.raises(system_voice.Unavailable):
        system_voice.render("Hello","en",1,threading.Event())
