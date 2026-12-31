"""Build the supplemental Kokoro dictionary without installing a Python package.

Use only the separately licensed CMU dictionary data in the pinned wheel.
No code from the archive is executed. Rebuilding the EXE uses the checked-in text file.
"""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import re
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
WHEEL_SHA = "4b4737c0fa52375b1601d7b63824f155879a824064b6ecac07d347eae60fc046"
CMU_SHA = "81917843c7f44ce2b094ac63873c2c7a4cf802040792c455ba3ca406891c3d22"
LICENSE_SHA = "bd4ce8e44170a5f9f481310ca85c51de3c4f851a65e679b40e603b143bd3542a"
US_SHA = "7daaab53a181be9885b853a8582bf1838186317e5dadacbcef9c426d6fa0da14"
GB_SHA = "c4cbb37316f62210dff52718a7afcaae24f50c032cc75ab47ae67b831d1049e7"
PHONES = {
    "AA":"ɑ", "AE":"æ", "AH":"ʌ", "AO":"ɔ", "AW":"W", "AY":"I", "B":"b", "CH":"ʧ",
    "D":"d", "DH":"ð", "EH":"ɛ", "ER":"ɜɹ", "EY":"A", "F":"f", "G":"ɡ", "HH":"h",
    "IH":"ɪ", "IY":"i", "JH":"ʤ", "K":"k", "L":"l", "M":"m", "N":"n", "NG":"ŋ",
    "OW":"O", "OY":"Y", "P":"p", "R":"ɹ", "S":"s", "SH":"ʃ", "T":"t", "TH":"θ",
    "UH":"ʊ", "UW":"u", "V":"v", "W":"w", "Y":"j", "Z":"z", "ZH":"ʒ",
}
NAMES = {"mayonaka":"mɑjOnˈɑkə", "mayonakavoice":"mɑjOnˈɑkəvˈYs", "xiaoye":"ʃWjˈɛ",
         "mina":"mˈinə"}
INCLUDE = frozenset("plugin plugins backend backends microsoft gmail popup wifi macbook xbox github".split())
# App terms that are absent even in the US speech dictionary. Primary words
# already defined in the engine's English dictionary remain untouched.
TECH = {
    "config":"kənfˈɪɡ", "configs":"kənfˈɪɡz", "codec":"kˈOdɛk", "codecs":"kˈOdɛks",
    "timestamp":"tˈImstæmp", "timestamps":"tˈImstæmps", "loopback":"lˈupbæk",
    "workspace":"wˈɜɹkspAs", "workspaces":"wˈɜɹkspAsɪz", "powershell":"pˈWəɹʃɛl",
    "emoji":"ɪmˈOʤi", "emojis":"ɪmˈOʤiz", "wechat":"wˈiʧæt", "gitlab":"ɡˈɪtlæb",
    "codebase":"kˈOdbAs", "prefixes":"pɹˈifɪksɪz", "hotkeys":"hˈɑtkiz",
    "hotkey":"hˈɑtki", "subprocess":"sˈʌbpɹɑsɛs", "bluetooth":"blˈutuθ",
    "voicemail":"vˈYsmAl", "username":"jˈuzəɹnAm", "timezone":"tˈImzOn",
    "timezones":"tˈImzOnz", "dropdown":"dɹˈɑpdWn", "executable":"ɛksˈɛkjətəbəl",
    "playlists":"plˈAlɪsts", "screenshot":"skɹˈinʃɑt", "screenshots":"skɹˈinʃɑts",
    "appstore":"ˈæpstɔɹ", "autosave":"ˌɔtOsˈAv", "bilibili":"bˌilibˈili", "bitrate":"bˈɪtɹAt",
    "callback":"kˈɔlbæk", "callbacks":"kˈɔlbæks", "changelog":"ʧˈAnʤlɔɡ",
    "checkbox":"ʧˈɛkbɑks", "checkboxes":"ʧˈɛkbɑksɪz", "frontend":"fɹˈʌntɛnd",
    "frontends":"fɹˈʌntɛndz", "fullscreen":"fˈʊlskɹin", "macos":"mˈækˌOˈɛs",
    "offscreen":"ˌɔfskɹˈin", "popups":"pˈɑpˌʌps", "signup":"sˈInʌp", "signups":"sˈInʌps",
    "threadpool":"θɹˈɛdpul", "vpn":"vˌipˌiˈɛn", "vscode":"vˌiˌɛskˈOd",
    "wakeword":"wˈAkwɜɹd", "webchat":"wˈɛbʧæt", "webpage":"wˈɛbpAʤ",
    "webpages":"wˈɛbpAʤɪz", "websocket":"wˈɛbsɑkɪt", "websockets":"wˈɛbsɑkɪts",
    "subfolder":"sˈʌbfOldəɹ", "subfolders":"sˈʌbfOldəɹz", "embeddings":"ɛmbˈɛdɪŋz",
    "readme":"ɹˈidmˌi", "quickstart":"kwˈɪkstˌɑɹt", "livestream":"lˈIvstɹim",
    "livestreams":"lˈIvstɹimz", "wav":"wˈAv", "yaml":"jˈæməl", "numpy":"nˈʌmpI",
    "pyinstaller":"pˈIɪnstˌɔləɹ", "pyside":"pˈIsˌId", "pyqt":"pˈIkjˌutˌi",
    "datacenter":"dˈAtəsˌɛntəɹ", "whatsapp":"wˈʌtsˌæp", "webp":"wˈɛbpˌi",
    "touchpad":"tˈʌʧpæd", "keybind":"kˈibInd", "keybinds":"kˈibIndz",
    "gitignore":"ɡˈɪtɪɡnˌɔɹ", "jsonl":"ʤˈAsənˌɛl", "chatbot":"ʧˈætbɑt",
    "chatbots":"ʧˈætbɑts", "tensorflow":"tˈɛnsəɹflO", "pytorch":"pˈItɔɹʧ",
    "ffmpeg":"ˌɛfˌɛfˈɛmpɛɡ", "runtime":"ɹˈʌntIm", "reinstall":"ɹˌiɪnstˈɔl",
    "unmute":"ʌnmjˈut", "unmuted":"ʌnmjˈutɪd", "uninstall":"ˌʌnɪnstˈɔl",
    "sandboxed":"sˈændbɑkst", "offline":"ˌɔflˈIn",
}
SUFFIXES = (("s",""), ("es",""), ("ies","y"), ("ied","y"), ("ing",""), ("ing","e"),
            ("ed",""), ("ed","e"), ("er",""), ("ers",""), ("ers","e"), ("est",""),
            ("ly",""), ("ily","y"), ("less",""), ("ness",""), ("ful",""))


def phones(sounds):
    out = []
    for sound in sounds:
        stress = sound[-1]
        if stress in "12":
            out.append("ˈ" if stress == "1" else "ˌ")
        if sound in ("ER0","AH0"):
            out.extend("əɹ" if sound == "ER0" else "ə")
        else:
            out.extend(PHONES[sound.rstrip("012")])
    return "".join(out)


def supplement(dictionary, us, british, *, full=False):
    result = dict(NAMES)
    for line in dictionary.splitlines():
        word, *pron = line.split("#",1)[0].split() or [""]
        if not pron or word in us or word in result:
            continue
        # Use the dictionary's own pronunciation for contracted and possessive
        # forms. Expanding every 's as "is" would change possessives and "has".
        if re.fullmatch("[a-z]{1,30}'(?:s|re|m|d|ve|ll|t)", word) and word.partition("'")[0] in us:
            result[word] = phones(pron)
        elif re.fullmatch("[a-z]{2,35}", word) and (full or word in british or word in INCLUDE or word in TECH
                or any(word.endswith(s) and word[:-len(s)]+base in us for s,base in SUFFIXES)):
            result[word] = phones(pron)
    for word, value in TECH.items():
        if word not in us:
            result[word] = value
    return result


def build(wheel, model, out, full=False):
    with wheel.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != WHEEL_SHA:
            raise ValueError("Expected the cmudict 1.1.1 universal wheel from PyPI")
    with ZipFile(wheel) as files:
        data = files.read("cmudict/data/cmudict.dict")
        notice = files.read("cmudict/data/LICENSE")
    us = (model/"lexicon-us-en.txt").read_bytes()
    gb = (model/"lexicon-gb-en.txt").read_bytes()
    if (hashlib.sha256(data).hexdigest() != CMU_SHA or hashlib.sha256(notice).hexdigest() != LICENSE_SHA
            or hashlib.sha256(us).hexdigest() != US_SHA or hashlib.sha256(gb).hexdigest() != GB_SHA):
        raise ValueError("Expected the pinned CMU data, license and Kokoro model dictionary")
    american = {s.split()[0] for s in us.decode().splitlines() if s.strip()}
    british = {s.split()[0] for s in gb.decode().splitlines() if s.strip()}
    result = supplement(data.decode(), american, british, full=full)
    allowed = {s.split(" ")[0] for s in (model/"tokens.txt").read_text("utf8").splitlines()}
    if any(not v or not set(v).issubset(allowed) for v in result.values()):
        raise ValueError("Unsupported phones for this model")
    ordered = [*NAMES, *sorted(set(result)-set(NAMES))]
    payload = "".join(k+" "+" ".join(result[k])+"\n" for k in ordered)
    out.mkdir(exist_ok=True, parents=True)
    (out/"CMUdict-LICENSE.txt").write_bytes(notice)
    (out/"mayonaka.lexicon").write_bytes(payload.encode())
    print(len(ordered), "entries,", len(payload.encode()), "bytes", hashlib.sha256(payload.encode()).hexdigest())


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("wheel", type=Path)
    p.add_argument("--model", type=Path, default=Path("D:/SherpaONNX-TTS/kokoro-multi-lang-v1_1"))
    p.add_argument("--out", type=Path, default=ROOT/"assets")
    p.add_argument("--full", action="store_true", help="Include rare names for comparison in a scratch folder")
    args = p.parse_args()
    build(args.wheel, args.model, args.out, args.full)
