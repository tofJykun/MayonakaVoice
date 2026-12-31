"""Names shared by the wake-word UI and per-turn voice guidance."""
import re

ZH = "晓夜"
EN = "Mayonaka"
NICKNAME = "小夜"
DEFAULTS = (ZH, EN)
IDENTITY = ("Your voice assistant name here is Mayonaka (晓夜 in Chinese, also 小夜). "
            "Use it if asked about your name. Do not add routine introductions.")


def wake_default(en=False):
    return EN if en else ZH


def saved_wake(name, en=False):
    value = name.strip()[:32]
    # Migrate the first version's default without rewriting custom wake words.
    if not value or value.casefold() == "dot" or value in DEFAULTS:
        return wake_default(en)
    return value


def about_name(text):
    return bool(re.search(
        r"你(?:自己)?(?:的)?(?:中文名|英文名|名字|叫什么|叫啥|叫什么名|是谁|怎么称呼|自称)|"
        r"(?:怎么|如何|该怎样)称呼你|自我介绍|介绍(?:一下)?你自己|"
        r"\b(?:your (?:name|nickname)|who are you|what (?:can|should) I call you|introduce yourself)\b|"
        r"お名前|あなたの名前|이름이 뭐", text, re.I))
