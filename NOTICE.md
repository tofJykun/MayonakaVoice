# MayonakaVoice 组件与许可 / Components and licenses

这是 Windows x64 可迁移安装包。软件来自本项目的 Source 目录。许可副本、来源和第三方声明位于 Licenses 与对应的 Runtime 子目录。原作者保有各自权利。分享前须核对目标用途及所附许可，尤其是商业部署、服务和再分发。此清单不替代各项目的许可原文。

## 基础包

- [CMU Pronouncing Dictionary](https://github.com/cmusphinx/cmudict) 的部分美式英语发音以适合 Kokoro 的音素表示补充到词典中，保留原模型的已有读音。仅使用单独许可的字典数据，见 Licenses/CMUdict-LICENSE.txt。生成脚本及涉及的摘要位于 Source/tools/english_lexicon.py。

- [OpenAI Codex](https://github.com/openai/codex/tree/rust-v0.180.0) 0.180.0，Windows x64 官方原生包。Apache-2.0，见 Licenses/Codex-LICENSE.txt 和 Codex-NOTICE.txt。登录及服务受各自账户条款约束。
- [Kokoro-82M v1.1 Mandarin](https://huggingface.co/hexgrad/Kokoro-82M-v1.1-zh) 由 hexgrad 发布，Apache-2.0。使用 [sherpa-onnx 公共转换包](https://github.com/k2-fsa/sherpa-onnx/releases/tag/tts-models) 的网络与字典，仅提取 zf_001、zm_069 两个说话人的样式参数，分别封装为 .voma。未附完整音色表。
- [SenseVoiceSmall](https://huggingface.co/FunAudioLLM/SenseVoiceSmall) 由阿里巴巴 FunAudioLLM / FunASR 提供，使用 sherpa-onnx INT8 转换。保留名称、作者及 FunASR 模型协议，见 Licenses/FunASR-MODEL.txt、SenseVoice.txt。
- [X-ASR](https://github.com/Gilgamesh-J/X-ASR)、[Silero VAD](https://github.com/snakers4/silero-vad)、[3D-Speaker](https://github.com/modelscope/3D-Speaker) 经 [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) 提供识别、端点和说话人校验。相关文件与来源见 Licenses。
- [OpenVoice](https://github.com/myshell-ai/OpenVoice)、[ContentVec](https://github.com/auspicious3000/contentvec) 与 [HuBERT-Soft](https://github.com/bshall/hubert) 提供通用音色转换与特征提取，使用 ONNX 导出。未附任何个人声纹、角色插件或用户输入录音。
- [Piper Plus](https://huggingface.co/ayousanz/piper-plus-base/tree/main/releases/zs-v1) 用于跨语种发音，配合从上述两种 Kokoro 合成朗读取得的参考特征。参见 Runtime/SherpaONNX-TTS/piper-plus/NOTICE.md。日语、粤语与拼音前端保留各自的安装包声明。
- Python、NumPy、sherpa-onnx、ONNX Runtime、PySide6 / Qt、Parselmouth、Piper、eSpeak NG、PyInstaller 及相关运行库的声明见 Licenses 和各组件目录。Source 含应用和构建脚本，第三方源码见 [Qt for Python](https://code.qt.io/cgit/pyside/pyside-setup.git/)、[Qt](https://download.qt.io/archive/qt/)、[Parselmouth](https://github.com/YannickJadoul/Parselmouth)、[Piper](https://github.com/OHF-Voice/piper1-gpl)、[eSpeak NG](https://github.com/espeak-ng/espeak-ng) 等上游项目。分发者须按实际使用的 GPL、LGPL 等许可履行提供对应源码、声明及允许替换库等义务。

## 用户可选下载

“完整安装与校验”只向指定语音目录写入选中的共享组件。各文件在安装前校验。具体版本、原始地址、大小和摘要见 Source/assets/component-pins.json。

- [sherpa-onnx 语言模型](https://github.com/k2-fsa/sherpa-onnx/releases/tag/tts-models) 分别沿用上游许可。包括粤语发音、Fanchen、MeloTTS、[Piper](https://huggingface.co/rhasspy/piper-voices)、[Supertonic 3](https://huggingface.co/Supertone/supertonic-3) 及 [Laura](https://huggingface.co/hectorandac/laura-tts-small)。请先查看各模型卡、使用限制和安装目录中的 LICENSE / MODEL_CARD。语言基础模型不会自动增加可选 .voma 音色。
- [可选 CUDA 运行时](https://docs.nvidia.com/cuda/eula/index.html) 与 [cuDNN](https://docs.nvidia.com/deeplearning/cudnn/latest/reference/eula.html) 由 NVIDIA 发布。仅在同意相应条款并有可用驱动时勾选。从 PyPI 下载官方 Windows 组件，另从 [sherpa-onnx wheels](https://huggingface.co/csukuangfj2/sherpa-onnx-wheels) 获取兼容的 GPU 运行库。
- 额外音色插件的使用条款由其来源决定。云服务和用户自备的音色不随本包分发。
- 从应用收音调用 Windows 的[进程音频回环接口](https://learn.microsoft.com/en-us/samples/microsoft/windows-classic-samples/applicationloopbackaudio-sample/)。需要虚拟麦克风时，请自行从 [VB-Audio](https://vb-audio.com/Cable/) 获取 VB-CABLE，按厂商许可使用。本包不包含该驱动或安装程序。
- 内存不足时临时朗读使用本机已安装的 Windows SAPI 桌面语音。发布包只提供本项目的适配器，不包含 Microsoft 语音包，也不会将系统语音导出为 .voma。此功能不会给音色列表增加额外条目。
- 小雅、超文使用的普通话文本前端在原有词典末尾增加本项目的拼读表和离线大小写转换规则。它们不含声音权重、录音或说话人特征。制作方法和恢复步骤见 Docs/BUILD.md。

This portable build includes the same application as the full installation, two Kokoro speaker profiles, a native Codex client and generic speech components. It excludes login state, personal recordings, extra voice packs and cloud credentials. The links above and the Licenses, Source and Runtime folders identify upstream projects, terms and changes. Review all licenses before redistribution or commercial use. Additional language engines and optional NVIDIA components are installed from the pinned upstream archives only after the user selects them. Their original terms apply.
