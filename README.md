<p align="center">
  <img src="assets/dot.png" width="72" alt="">
</p>

<h1 align="center">MayonakaVoice · 晓夜</h1>

<p align="center">
  <a href="#english">English</a> · <a href="#简体中文">简体中文</a> ·
  <a href="https://github.com/tofJykun/MayonakaVoice/releases"><strong>Windows x64 下载 / Downloads</strong></a>
</p>

<p align="center">
  <a href="docs/INSTALL.md"><strong>Illustrated setup guide</strong></a> ·
  <a href="docs/INSTALL.zh-CN.md"><strong>中文安装图解</strong></a> ·
  <a href="https://github.com/tofJykun/MayonakaVoice/raw/main/docs/MayonakaVoice-QuickStart.html">Offline HTML / 离线版</a>
</p>

Talk to a Codex session while you work and hear its replies through your headphones. MayonakaVoice handles speech recognition and the two included voices locally on Windows.

选中一个 Codex 会话，开口交代任务，戴着耳机听回复。晓夜在 Windows 本机完成语音识别和两款自带音色的合成。

## English

![MayonakaVoice on Windows showing an example conversation about pause settings](docs/images/conversation-en.png)

### Start a conversation

Follow the [step-by-step guide with screenshots](docs/INSTALL.md). It covers sign-in, optional components, voice previews and your first conversation.

1. In [Releases → Assets](https://github.com/tofJykun/MayonakaVoice/releases), download **MayonakaVoice-Setup-x64.zip**. Extract the small ZIP and open **MayonakaVoice-Setup.exe**. The *Source code* downloads are for developers.
2. Click **Install**. Setup downloads and verifies 36 parts (1.67 GiB total). Allow 4.5 GiB during installation and 2.63 GiB afterwards. Retry in the same folder to reuse completed downloads. For manual downloads, see [offline installation](docs/INSTALL.md#offline).
3. Launch **MayonakaVoice.exe**. Click **EN** to switch languages. In **Setup & sign-in**, sign in with your own ChatGPT account or connect a signed-in Codex installation.
4. Choose a chat or start a new one. Click **Start talking** once to keep listening in the background. Press **Esc** to stop. For a single request, hold **F8** while speaking and release it when done.

Try asking *“What changed in this project since the last commit?”* For tasks that can change files, enable transcript review so you can check the request before it reaches Codex.

### Make it work the way you speak

| If you want to… | Try this |
|---|---|
| Pause in the middle of a sentence | Under **Voice settings → Audio → End of speech**, start with **1.2 s**. Choose Auto or enter any value from 0.2 to 3 seconds. |
| Speak only when addressed | Under **Wake**, turn off **Respond to all speech**. Say “Mayonaka” and continue within five seconds. Choose Exact, Balanced, Phonetic or Relaxed matching. |
| Hear replies in another voice | Preview a voice, or put a trusted `.voma` file in the **Voice folder** and rescan. Keep at least one base Kokoro voice installed. |
| Read a formula or emphasize a word | Enable a rule for the current chat under **Chat rules**. Brief replies, reading cues and spoken symbols are independent. Changing a rule sends one instruction to that chat. |
| Use audio from another program | Choose **From app** on Windows build 20348 or later. A browser may capture several tabs. Sending speech to a meeting microphone requires a separately installed virtual audio cable. |

**Languages and privacy.** The package recognizes Mandarin, English, Japanese, Korean and Cantonese, and reads Mandarin and English with two Kokoro voices. **Install and verify** offers additional languages and optional NVIDIA acceleration. Codex receives submitted text and needs an account and network connection. Optional cloud voices send the text to their provider when enabled. Keep your `data` folder, credentials and personal voices private.

[Setup and troubleshooting](docs/PORTABLE.txt) · [Voice plug-ins](docs/VOICE-FORMAT.md#on-another-windows-pc) · [Speech cues](docs/VOICE-GUIDE.md) · [Build from source](#build--构建)

## 简体中文

![晓夜在 Windows 上的对话示例，展示如何调整换气时的等待时间](docs/images/conversation-zh.png)

### 开始对话

第一次安装可以跟着[中文版分步图解](docs/INSTALL.zh-CN.md)操作，从解压登录、安装可选组件，到试听音色和第一次对话，每一步都附有截图。

1. 打开 [Releases 发布页](https://github.com/tofJykun/MayonakaVoice/releases)，在 **Assets** 下只需先下载 **MayonakaVoice-Setup-x64.zip**。解压后双击 **MayonakaVoice-Setup.exe**。GitHub 自动生成的 *Source code* 压缩包仅含源码。
2. 点 **开始安装**。安装器会自动下载并校验 36 个分卷，共约 1.67 GiB。安装期间请预留 4.5 GiB，完成后程序约占 2.63 GiB。中断后选相同目录重试，可复用已下载的分卷。也可以[离线安装](docs/INSTALL.zh-CN.md#offline)。
3. 点 **打开文件夹**，双击 **MayonakaVoice.exe**，进入 **安装与登录**。用自己的 ChatGPT 账号登录，或选择已登录的 Codex 客户端。
4. 选择已有会话或新建会话。点一次 **开始对话** 即可在后台持续收音，按 **Esc** 停止。只说一次时可以按住 **F8**，说完松开。

可以先问一句「这个项目从上次提交到现在，改了哪些内容？」如果会话能修改文件，建议开启发送前核对，确认转写无误再交给 Codex。

### 调整收音与朗读

| 使用场景 | 操作 |
|---|---|
| 一换气就提前发送 | 在 **语音设置 → 声音 → 收音等待时间** 先试 **1.2 秒**。可选自动判断，也可在 0.2–3 秒间拖动或输入数值。 |
| 只在叫名字时回答 | 在 **呼叫** 页关闭 **主动应答**。单独叫一声「晓夜」，默认有 5 秒接着说。四档匹配从精确到宽松，默认的同音档也接受「宵夜」「咲夜」「小叶」。 |
| 想换个声音 | 在音色列表里试听。将来源可信的 `.voma` 文件复制到 **音色文件夹** 并重新扫描即可导入。移走文件、重新扫描即可移除。请保留至少一款基础 Kokoro 音色。 |
| 希望回答简短、公式听得明白 | **会话规则** 可分别切换简短口语、朗读标注和符号转读。每次切换只向当前会话发送一次相应说明。 |
| 把视频声音当作输入 | Windows 内部版本 20348 及以上可用 **从应用收音**。浏览器的多个标签页可能同时被录入。要把朗读送到会议麦克风，还需另装虚拟音频线。 |

**语言与隐私。** 基础包支持普通话、英语、日语、韩语和粤语识别，两款 Kokoro 音色可朗读普通话和英语。其他语言组件及 NVIDIA 加速可从「完整安装与校验」选装。Codex 需要网络和账号，会接收已提交的文字。自行启用云端音色后，朗读文字会交给相应服务商处理。请妥善保管个人 `data` 目录、登录信息和自备音色。

[安装与排错](docs/PORTABLE.txt) · [音色插件格式](docs/VOICE-FORMAT.md) · [句子音标设计](docs/PROSODY.md) · [技术说明](docs/TECHNICAL.md)

## Build / 构建

Use Windows x64, CPython 3.11 and a MinGW-w64 C++17 compiler on PATH. The repository contains the application source. Speech models and runtime libraries are distributed in the Windows release.

在 Windows x64 上准备 CPython 3.11 和支持 C++17 的 MinGW-w64，并将 `g++.exe` 加入 PATH。以下命令在仓库根目录的 PowerShell 中执行。普通用户直接下载 Windows 发布包即可。

```powershell
py -3.11 -m venv .venv
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install -r requirements-dev.txt
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\build.ps1
```

For a local build, point **Setup & sign-in** at the model folders from the extracted Windows package. See the [build guide](docs/BUILD.md) for runtime paths and verification.

自行构建后，在「安装与登录」中指定 Windows 发布包解压出的模型目录。依赖路径和校验方法见[构建说明](docs/BUILD.md)。

The [setup source and packaging guide](distribution/README.md) describe the GitHub download format, checksum verification and offline tests.

[安装器源码和打包说明](distribution/README.md)介绍了分卷方式、校验流程与离线测试。

## Components / 第三方组件

MayonakaVoice is an independent desktop client. Third-party software, models and voices retain their respective licenses. See [NOTICE.md](NOTICE.md) and [Licenses](Licenses/). Use only voices you have permission to use.

晓夜是独立开发的桌面客户端。第三方软件、模型和音色分别适用各自的许可，详见[组件说明](NOTICE.md)和[许可原文](Licenses/)。请仅使用有权使用的音色。
