"""Display an evidence label independently of the voice pack's marketing name."""


ADAPTED = frozenset(("gsv:cinderella_cn", "gsv:worldfood_cn"))


def adapted(key: str, metadata=None) -> bool:
    """Recognize local training declarations in newly imported speech packs."""
    if key in ADAPTED or key.startswith("rvc:mv_"):
        return True
    if not key.startswith("gsv:"):
        return False
    if metadata is None:
        from .paths import TTS_HOME
        from .voicepack import get
        pack = get(TTS_HOME, key)
        metadata = pack.meta if pack is not None else {}
    clips = metadata.get("training_clips")
    return metadata.get("approx") is True and type(clips) is int and clips > 0


def evidence(key: str, en=False, *, metadata=None) -> str:
    family = key.partition(":")[0]
    if family in ("profile", "openvoice") or adapted(key, metadata):
        return "Approx. / unverified" if en else "近似 / 待验证"
    if family in ("rvc", "sovits", "gsv", "bvp"):
        return "Community / unverified" if en else "社区 / 待验证"
    if family == "niao":
        return "Spliced / unverified" if en else "拼接 / 待验证"
    return ""


def picker_name(key: str, name: str, en=False, *, metadata=None) -> str:
    status = evidence(key, en, metadata=metadata)
    if not status:
        return name
    # Keep the full name and the ID in search and the tooltip. Put the
    # assessment first so that long custom names can't push it off screen.
    short = name
    for ending in (" · 本地近似", " · 对白近似", " · Approx.", " · AI 模拟 · 本地"):
        short = short.removesuffix(ending)
    return f"{status}   ·   {short}"
