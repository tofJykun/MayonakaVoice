"""Cantonese context-sensitive readings for VITS. Keep display text unchanged."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import sys

# The private glyphs are an internal bridge from IPA tokens to Sherpa's per-character
# lexicon. No glyph is sent to Codex or shown in the reply.
BASE = 0xE000


def lexicon(home):
    return home / "cantonese/phonetic-lexicon.txt"


def _tokens(home):
    table = home / "vits-cantonese-hf-xiaomaiiwn/tokens.txt"
    data = {}
    for line in table.read_text(encoding="utf-8").splitlines():
        phone, n = line.rsplit(" ", 1)
        if len(phone) == 1 and not phone.isspace():
            data[phone] = chr(BASE + int(n))
    return data


def prepare(home: Path):
    original = home / "vits-cantonese-hf-xiaomaiiwn/lexicon.txt"
    table = _tokens(home)
    content = original.read_text(encoding="utf-8").rstrip() + "\n"
    content += "".join(f"{alias} {phone}\n" for phone, alias in table.items())
    path = lexicon(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(content, encoding="utf-8", newline="\n")
    tmp.replace(path)


@lru_cache(maxsize=1)
def _load(home):
    where = str(home / "cantonese")
    if where not in sys.path:
        sys.path.append(where)
    from ToJyutping import get_ipa_list
    return get_ipa_list, _tokens(home)


def phones(ipa):
    # Match the inventory used by the installed VITS pack. The two dictionaries
    # transcribe the short checked and nasal finals differently.
    return (ipa.replace("t͡s", "ʦ").replace("̯", "").replace("̑", "").replace("̍", "̩")
            .replace("eŋ", "ɪŋ").replace("ek̚", "ɪk̚").replace("oŋ", "ʊŋ").replace("ok̚", "ʊk̚"))


def encode(text, home):
    if not lexicon(home).is_file():
        return text
    try:
        g2p, table = _load(home)
    except ImportError:
        return text
    out = []
    for letter, ipa in g2p(text):
        if not ipa:
            out.append(letter)
            continue
        pron = phones(ipa).replace(".", "")
        if pron and all(p in table for p in pron):
            out.extend(table[p] for p in pron)
        else:
            out.append(letter)
    return "".join(out)
