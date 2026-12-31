"""Compact Korean front end for Laura, using Hangul decomposition and surface sandhi."""
from __future__ import annotations

import re
import unicodedata

# Model alphabet and training conventions from hectorandac/laura-tts-small (Apache-2.0).
_L = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
_T = "·ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ"
_ONSET = dict(zip(_L, "k k͈ n t t͈ ɾ m p p͈ s s͈ - tɕ tɕ͈ tɕʰ kʰ tʰ pʰ h".split()))
_ONSET["ㅇ"] = ""
_VOWEL = "a ɛ ja jɛ ʌ e jʌ je o wa wɛ we jo u wʌ we wi ju ɯ ɯi i".split()
_CODA = {"·":"", "ㄱ":"k̚", "ㄴ":"n", "ㄷ":"t̚", "ㄹ":"l", "ㅁ":"m", "ㅂ":"p̚", "ㅇ":"ŋ"}
_SINGLE = dict(zip(_T, "·ㄱㄱㄱㄴㄴㄴㄷㄹㄱㅁㄹㄹㄹㅂㄹㅁㅂㅂㄷㄷㅇㄷㄷㄱㄷㅂㄷ"))
_SPLIT = dict(zip("ㄳㄵㄶㄺㄻㄼㄽㄾㄿㅀㅄ", ["ㄱㅅ","ㄴㅈ","ㄴㅎ","ㄹㄱ","ㄹㅁ","ㄹㅂ","ㄹㅅ","ㄹㅌ","ㄹㅍ","ㄹㅎ","ㅂㅅ"]))
_TENSE = dict(zip("ㄱㄷㅂㅅㅈ", "ㄲㄸㅃㅆㅉ"))
_AIR = dict(zip("ㄱㄷㅂㅈ", "ㅋㅌㅍㅊ"))
_DIGITS = "영일이삼사오육칠팔구"
_UNITS = " 십백천"
_BIG = ("", "만", "억", "조", "경")


def number(match):
    digits = match[0]
    if digits.startswith("0") or len(digits) > 16:
        return "".join(_DIGITS[int(d)] for d in digits)
    n = int(digits)
    parts = []
    for large in _BIG:
        q = n % 10000
        n //= 10000
        if not q:
            continue
        block = ""
        for pos, digit in enumerate(reversed(str(q))):
            d = int(digit)
            if d:
                block = ("" if d == 1 and pos else _DIGITS[d]) + _UNITS[pos].strip() + block
        parts.insert(0, block + large)
    return "".join(parts)


def syllables(text):
    phones = []
    for c in text:
        n = ord(c) - 0xAC00
        phones.append([_L[n // 588], (n // 28) % 21, _T[n % 28]])
    for a,b in zip(phones, phones[1:]):
        final, onset = a[2], b[0]
        if final == "·":
            continue
        left, right = _SPLIT.get(final, "·"+final)
        if onset == "ㅇ" and final != "ㅇ":
            if right == "ㅎ":
                a[2] = left
            elif right in "ㄷㅌ" and b[1] == 20:
                a[2], b[0] = left, "ㅈ" if right == "ㄷ" else "ㅊ"
            else:
                a[2], b[0] = left, ("ㅆ" if right == "ㅅ" and left != "·" else right)
            continue
        if right == "ㅎ" and onset in _AIR:
            a[2], b[0] = left, _AIR[onset]
            continue
        if onset == "ㅎ" and right in _AIR:
            a[2], b[0] = left, _AIR[right]
            continue
        last = _SINGLE[final]
        if last == "ㄴ" and onset == "ㄹ" or last == "ㄹ" and onset == "ㄴ":
            a[2], b[0] = "ㄹ", "ㄹ"
        elif onset in "ㄴㅁㄹ" and last in "ㄱㄷㅂㅇㅁ":
            a[2] = {"ㄱ":"ㅇ","ㄷ":"ㄴ","ㅂ":"ㅁ"}.get(last,last)
            if onset == "ㄹ":
                b[0] = "ㄴ"
        elif last in "ㄱㄷㅂ" and onset in _TENSE:
            b[0] = _TENSE[onset]
    return [(o, v, _SINGLE[c]) for o, v, c in phones]


def word_ipa(text):
    return "".join(_ONSET[o] + _VOWEL[v] + _CODA[c] for o, v, c in syllables(text))


def token_ids(text, vocab, home):
    text = unicodedata.normalize("NFC", text)
    text = re.sub("[0-9]+", number, text)
    text = text.translate(str.maketrans("。？！、，", ".?!,,"))
    ipa = ""
    for run in re.findall(r"[가-힣]+|[A-Za-z]+(?:'[a-z]+)?|[,.!?;:]", text):
        if "가" <= run[0] <= "힣":
            ipa += " " + word_ipa(run)
        elif run[0].isascii() and run[0].isalpha():
            from .library import _bridge, _phoneme_lock
            with _phoneme_lock:
                lib = _bridge(home)
                lib.set_voice("en-us")
                ipa += " " + " ".join(part[0] for part in lib.get_phonemes(run))
        else:
            ipa += run
    ids = [vocab["^"][0], vocab["_"][0]]
    for symbol in unicodedata.normalize("NFD", ipa.strip()):
        if symbol in vocab:
            ids.extend((vocab[symbol][0], vocab["_"][0]))
    if len(ids) <= 2:
        raise ValueError("No Korean phonemes")
    return ids + [vocab["$"][0]]
