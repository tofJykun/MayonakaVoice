"""Create the local, bilingual plug-in lookup from the installed files. No speech inference."""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path
import html
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dot import voicepack
from dot.provenance import evidence
from dot.settings import TTS_HOME, voices
from tools.evidence import voice_id
from tools.release import VOICES

FAMILIES = {
    "gsv": "GPT-SoVITS", "bvp": "BertVITS2pp", "rvc": "RVC", "sovits": "SoVITS",
    "niao": "音节拼接", "profile": "参考音色", "cast": "VITS 角色配音",
    "melo": "MeloTTS", "yue": "粤语", "piper": "Piper",
    "kokoro": "Kokoro", "fanchen": "凡尘", "google": "Google 联网入口",
    "volc": "火山引擎联网入口",
}


def escape(value):
    return html.escape(" ".join(value.split()), quote=False).replace("|", "&#124;").replace("`", "&#96;")


def build():
    packs, errors = voicepack.scan(TTS_HOME)
    zh, en = voices(services=True), voices(True, services=True)
    if errors or not packs or set(zh) != set(en) or set(zh) != set(packs):
        raise ValueError("Check plug-in files and the two display languages first")
    ordered = defaultdict(list)
    offline = {}
    for key in zh:
        family = key.partition(":")[0]
        if packs[key].meta["kind"] != "service":
            offline[key] = voice_id(packs[key])
        ordered[family].append(key)
    installed = json.loads((ROOT / "reports/installed.json").read_bytes())
    if not installed["ok"] or len(packs) != installed["file_count"] or offline != installed["offline"]:
        raise ValueError("Run tools/verify_install.py on the same installation")
    rows = [
        "# 本机音色文件对照表",
        "",
        f"共有 **{len(offline)} 个离线音色** 和 **{len(zh)-len(offline)} 个联网入口**。按 Ctrl+F 搜索中英文名、编号或文件名。",
        "离线音色包括共用同一个模型的不同说话人。联网入口只存服务选择，默认隐藏，使用时会把朗读文字发给服务商。",
        "",
        "在主界面点当前音色名，打开 **音色文件夹**。本机默认目录为 `D:\\SherpaONNX-TTS\\Voices`。"
        "移到新电脑前按[安装说明](PORTABLE.txt)装好公共组件，"
        "只复制有权使用的文件到 `Runtime\\SherpaONNX-TTS\\Voices`，在列表里重新扫描。"
        "删除前先切换到其他声音。文件大小不含共享引擎。原始发布包只带标有“随包”的两个声音。",
        "",
        "[试听常用音色](../Start.html) · [来源与补录建议](VOICE-QUALITY.md) · [添加或删除插件](VOICE-FORMAT.md)",
        "",
    ]
    for family in [*FAMILIES, *sorted(set(ordered)-FAMILIES.keys())]:
        if not ordered[family]:
            continue
        title = FAMILIES.get(family, family)
        rows.extend([f"## {escape(title)}（{len(ordered[family])}）", "",
                     "| 显示名称 | English | 编号 | 文件名 | 大小 | 说明 |",
                     "|---|---|---|---|---:|---|"])
        for k in ordered[family]:
            pack = packs[k]
            n = pack.path.stat().st_size
            size = f"{n/1048576:.1f} MiB" if n >= 1048576 else f"{max(1, round(n/1024))} KiB"
            note = "随包" if k in VOICES else ("需联网" if k not in offline else evidence(k) or "本机")
            rows.append(f"| {escape(zh[k])} | {escape(en[k])} | `{escape(k)}` | `{escape(pack.path.name)}` | {size} | {note} |")
        rows.append("")
    return "\n".join(rows)


if __name__ == "__main__":
    result = ROOT/"docs/VOICES.md"
    result.write_text(build(), encoding="utf-8")
    print(result)
