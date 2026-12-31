"""Session rules are explicit, replaceable snapshots. Never attach them to ordinary turns."""
from dataclasses import dataclass
from hashlib import sha256

from .paths import ROOT


@dataclass(frozen=True)
class Rule:
    bit: int
    file: str
    title: tuple[str, str]
    detail: tuple[str, str]
    stop: tuple[str, str]


RULES = (
    Rule(1, "BRIEF-REPLIES.md", ("简短口语", "Brief spoken replies"),
         ("先说结论，用简短自然的话回答，保留必要的细节和文件。",
          "Lead with a short, natural answer. Keep essential details and files."),
         ("回复长度和措辞恢复按任务需要决定。", "Let the task determine length and wording.")),
    Rule(2, "VOICE-GUIDE.md", ("朗读标注", "Speech cues"),
         ("让当前会话提示语气、断句和重音，并按标注朗读。纯文本仍沿用本地设置。",
          "Ask this chat for tone, phrasing and emphasis. Play its cues here. Plain replies keep your local settings."),
         ("停止在回复中添加朗读标记。", "Stop adding speech cues.")),
    Rule(4, "SYMBOL-READING.md", ("符号转读", "Speak symbols"),
         ("请会话把公式、单位和特殊符号写成意思明确的读法。可与朗读标注一起用。",
          "Ask the chat to spell out formulas, units and symbols unambiguously. Works with speech cues."),
         ("停止专门展开公式和符号的读法。", "Stop spelling out formulas and symbols for speech.")),
)


def marker(thread_id):
    # Never use a stored marker to address a session.
    return sha256(thread_id.lower().encode("utf-8")).hexdigest()[:32]


def request(old, new, en=False):
    """One transition, one message. Only the newly enabled rule discloses its path."""
    if any(type(mask) is not int or not 0 <= mask <= 7 for mask in (old, new)):
        raise ValueError("Invalid session preference")
    rule = next((r for r in RULES if r.bit == old ^ new), None)
    if rule is None:
        raise ValueError("Change exactly one session preference")
    active = (", " if en else "、").join(r.title[en] for r in RULES if r.bit & new)
    title = rule.title[en]
    if rule.bit & new:
        path = ROOT / "docs" / rule.file
        if not path.is_file():
            raise FileNotFoundError(str(path))
        action = (f'Enable “{title}”. Read its local guide "{path}". If unreadable, say so without guessing.'
                  if en else f'开启“{title}”。请读取本地指南“{path}”。若无法读取，请明确说明，勿猜测。')
    else:
        action = (f'Disable “{title}”. ' if en else f'关闭“{title}”。') + rule.stop[en]
    if en:
        return (f'[MayonakaVoice / this chat] {action} Active rules now: {active or "none"}. '
                'This list replaces all previous MayonakaVoice preferences in this chat. '
                'Keep only the listed rules until changed. Explicit task requirements take priority. Confirm briefly.')
    return (f'【晓夜 · 当前会话】{action}现在生效的规则为{active or "无"}。'
            '本清单替代本会话此前的晓夜设置，后续只沿用清单内的规则，直到下次修改。'
            '用户明确的任务要求优先。请简短确认。')
