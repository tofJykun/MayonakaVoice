"""Expand quantities for local bilingual readers whose number rules are Mandarin-only."""
from __future__ import annotations

import re
from datetime import date

from .bertvoice import english_number
from .semantic import _quantity


_GROUPS = re.compile(r"(?<![0-9,])[0-9]{1,3}(?:,[0-9]{3})+(?![0-9]|,[0-9])")
_CLOCK = re.compile(r"(?<![0-9:])([01]?[0-9]|2[0-3]):([0-5][0-9])(?![0-9:])")
_VALUE = re.compile(
    r"(?P<sign>(?<![a-zA-Z0-9])[+−-])?(?P<unit>[$£€]?)(?P<whole>[0-9]+)"
    r"(?P<decimal>(?:\.[0-9]+)*)(?P<percent>[ \t]*%)?"
)
_UNITS = {"$": ("dollar", "dollars", "美元"), "£": ("pound", "pounds", "英镑"),
          "€": ("euro", "euros", "欧元")}
_YEAR_MONTH_DAY = re.compile(r"(?<![0-9])([0-9]{4})([-/])([0-9]{1,2})\2([0-9]{1,2})(?![0-9])")
_MONTHS = ("", "January", "February", "March", "April", "May", "June",
           "July", "August", "September", "October", "November", "December")
_HAN = "零一二三四五六七八九"


def _digits(text):
    return " ".join(english_number(int(c)) for c in text)


def _words(text):
    # Keep long identifiers and leading zeroes. Never parse a long identifier as an integer.
    return _digits(text) if len(text) > 8 or text[0] == "0" else english_number(int(text))


def _ordinal(n):
    number = english_number(n)
    start, _, last = number.rpartition(" ")
    words = {"one": "first", "two": "second", "three": "third", "five": "fifth",
             "eight": "eighth", "nine": "ninth", "twelve": "twelfth"}
    suffix = words.get(last, last[:-1] + "ieth" if last.endswith("y") else last + "th")
    return (start + " " + suffix).strip()


def _calendar(match, en):
    year, _, month, day = match.groups()
    try:
        value = date(int(year), int(month), int(day))
    except ValueError:
        return match[0]
    if en:
        return f"{_MONTHS[value.month]} {_ordinal(value.day)}, {english_number(value.year)}"
    return "".join(_HAN[int(c)] for c in year) + f"年{value.month}月{value.day}日"


def _time(match, en):
    hours, minutes = match.groups()
    if en:
        if not int(hours) and minutes == "00":
            return "midnight"
        hour = english_number(int(hours))
        if minutes == "00":
            rest = match.string[match.end():]
            return hour if re.match(r"\s*[ap]\.?\s*m\b", rest, re.I) else hour + " o'clock"
        return hour + (" oh " if minutes.startswith("0") else " ") + english_number(int(minutes))
    return _quantity(str(int(hours))) + "点" + ("整" if minutes == "00" else _quantity(minutes) + "分")


def _value(match, en):
    sign, unit, whole, suffix, percent = match.groups()
    pieces = suffix.split(".")[1:]
    if en:
        phrase = ("plus " if sign == "+" else "minus " if sign else "") + _words(whole)
        if len(pieces) > 1:
            phrase += "".join(" dot " + _words(s) for s in pieces)
        elif pieces:
            phrase += " point " + _digits(pieces[0])
        if percent:
            phrase += " percent"
        if unit:
            phrase += " " + _UNITS[unit][0 if whole == "1" and not suffix else 1]
        return phrase
    # Keep plain Mandarin integers for the original telephone and date rules.
    if not (unit or sign or percent or pieces):
        return whole
    prefix = "正" if sign == "+" else "负" if sign else ""
    phrase = prefix + ("百分之" if percent else "") + _quantity(whole)
    for part in pieces:
        phrase += "点" + "".join(_HAN[int(c)] for c in part)
    return phrase + (_UNITS[unit][2] if unit else "")


def expand(text: str, language: str) -> str:
    """Only transform local reader input. The UI and the conversation keep the source text."""
    if language not in ("zh", "en") or not re.search("[0-9]", text):
        return text
    en = language == "en"
    text = _GROUPS.sub(lambda m: m[0].replace(",", ""), text)
    text = _YEAR_MONTH_DAY.sub(lambda m: _calendar(m, en), text)
    if en:
        text = re.sub(r"(?<!\w)([1-9][0-9]{0,6})(?:st|nd|rd|th)\b", lambda m: _ordinal(int(m[1])), text, flags=re.I)
        text = re.sub(r"(?<=\d)\s*([AaPp])\.?[Mm](?=[.,?!\s]|$)", lambda m: " " + m[1].upper() + " M", text)
    else:
        # Years are pronounced digit-by-digit in Mandarin.
        text = re.sub(r"(?<![0-9])([0-9]{2,4})(?=年)",
                      lambda m: "".join(_HAN[int(c)] for c in m[0]), text)
    text = re.sub(r"(?<![0-9.a-zA-Z])\.(?=[0-9])", "0.", text)

    def pad(m, phrase):
        if en:
            if m.start() and m.string[m.start()-1].isascii() and m.string[m.start()-1].isalpha():
                phrase = " " + phrase
            if m.end() < len(m.string) and m.string[m.end()].isascii() and m.string[m.end()].isalpha():
                phrase += " "
        return phrase

    text = _CLOCK.sub(lambda m: pad(m, _time(m, en)), text)
    return _VALUE.sub(lambda m: pad(m, _value(m, en)), text)
