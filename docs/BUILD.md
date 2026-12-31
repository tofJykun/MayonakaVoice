# MayonakaVoice 的构建与诊断

适用 Windows x64。日常使用双击 MayonakaVoice.exe。换电脑时按[安装图解](INSTALL.zh-CN.md)下载安装器，也可以将安装器和全部分卷一起带到新电脑离线安装。用户无需安装 Python、Node.js 或编译器。

维护者可查看 [GitHub 分卷与安装器构建说明](../distribution/README.md)。主程序的构建、完整 ZIP 的生成和用于发布的分卷是三个独立步骤。

## 文件布局

| 相对路径或名称 | 用途 |
|---|---|
| MayonakaVoice.exe | 双击启动的 Windows 桌面程序。 |
| AppRuntime | 与 EXE 匹配的 Python、Qt 和语音推理库。启动时直接加载，不需要先解压。 |
| Runtime/Codex/bin/codex.exe | 随包提供的原生客户端。登录交给 Codex 自行管理。 |
| Runtime/SherpaONNX-ASR | SenseVoice、X-ASR、Silero、声纹筛选和呼叫词处理。 |
| Runtime/SherpaONNX-TTS | 共享模型、语种前端、变声组件和 Voices/*.voma。完整安装时可选语言组件和 GPU 库。 |
| portable.json | 原始文件大小与 SHA-256。校验允许用户增删声音插件。 |
| Docs/VOICE-GUIDE.md、BRIEF-REPLIES.md、SYMBOL-READING.md、PROSODY.md | 三份双语会话规则与句子音标设计。按需开关，普通请求不附加教学 |
| data | 本用户的设置、字体和临时缓存。切勿复制给其他人。 |
| Source | 程序源码、构建脚本与测试。原开发目录中这些文件直接位于项目根目录。 |
| Licenses | 第三方许可与原始出处。另见 [组件说明](REDISTRIBUTION.md)。 |

在“安装与登录”中能手动选择 Codex、识别目录、合成目录和新对话的工作目录。包内位置保存为相对路径。环境变量 MAYONAKA_CODEX、MAYONAKA_ASR_HOME、MAYONAKA_TTS_HOME 可显式覆盖对应探测结果。语音目录优先使用包内 Runtime。开发目录没有 Runtime 或 portable.json 时回退到 D 盘的 SherpaONNX-ASR、SherpaONNX-TTS。设置 DOT_CPU=1 可在下一次启动时禁用可选 GPU 组件。

## 启动选项和设置

“语音设置 → 声音 → 收音等待时间”可拖动或输入 0.2–3 秒。配置项 `silence_ms` 为 0 时自动判断，手动时为 200–3000 毫秒。单独的 `wake_match` 可选择精确、标准、同音（默认）和宽松。请在“呼叫”页关闭主动应答后设置。保存并重新开始收音即可。

界面默认从 Windows 获取系统字体，中文可回退到 Microsoft YaHei UI。发布打包器禁止加入常见字体文件，也不复制本机 data 目录。用户自行导入的字体只在自己的安装目录中加载。

“语音设置 → 声音 → 根据内存调整软件功能”对应 `adaptive_memory`。首次启动及没有该项的旧配置都默认为关闭。关闭时不依照内存门槛限制兼容 GPU、双路识别或语音模型的加载。开启后可以推迟预加载、释放闲置模型并在空闲时重试。即使先核对应用转写也会尽量预热所选音色。余量不足时可以推迟到实际朗读再尝试加载，首句可能更慢。“为游戏留出显卡”独立且优先。保存会更新后续语音加载，重新选择 CPU 或 GPU 需要重启程序。原理和门槛见[技术说明](TECHNICAL.md#根据内存调整软件功能)。

点击“收听应用”后默认一直等待。配置 `app_wait_seconds` 为 0 时没有静音上限，否则为 5 到 300 秒，每格 5 秒。按 Esc、目标退出、实际错误仍会停止。未产生声音不会触发麦克风的回调超时。按住 F8 时以松开作为结束。

## 重新构建桌面程序

在含 main.py 的目录运行以下 PowerShell 命令。构建使用 64 位 CPython 3.11，已在 3.11.3 验证。另需可从 PATH 找到的 MinGW-w64 g++，目标为 x86_64-w64-mingw32，支持 C++17。native/build.ps1 构建 MayonakaAudio.dll 进程回环库与 MayonakaSpeech.dll 离线朗读适配器，后者需要 MinGW 的 SAPI 头文件和导入库。PyInstaller 将两者放入 AppRuntime/native。使用者不需另装编译器，Windows 临时朗读只调用已安装的同语种桌面语音。请先关闭准备替换的程序。

~~~powershell
New-Item -ItemType Directory -Force .work\tmp | Out-Null
$env:TEMP = (Resolve-Path '.work\tmp').Path
$env:TMP = $env:TEMP
$env:PYTHONUTF8 = '1'
py -3.11 -m venv .venv
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install --no-cache-dir -r requirements-dev.txt
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\build.ps1
Get-FileHash -LiteralPath .\MayonakaVoice.exe -Algorithm SHA256
~~~

从发布包的 Source 构建时，在发布包的副本中将新 EXE 和 AppRuntime 一起放回与 Runtime 同级，或通过安装页指定依赖。自行重建会改变校验值，原版完整性检查会把替换过的 EXE 列为已改变。保留原 ZIP 便于复原。用于导出模型的 PyTorch 等大型依赖只列在 requirements-export.txt，运行程序和构建 EXE 均无需这些依赖。

构建时至少保留 1 GiB 可用空间。构建脚本生成目录版并核对依赖清单。更新时不要混用不同构建的 AppRuntime。清单只增加文件、原有文件与上一次安装记录一致时，可以原位更新。旧版含未知文件、清单有删减或校验失败时，先将旧 EXE 和旧 AppRuntime 一起移到备份目录，再重新构建。发布 ZIP 写入新文件并逐项校验后才替换旧包。创建时按未压缩文件大小加 512 MiB 预留空间。Windows 临时配置测试也会在启动前检查磁盘余量。

## 英语补充词典

构建 EXE 直接使用 assets/mayonaka.lexicon。它补充英文词形、软件词汇和称呼，保留模型已有的发音。字典基于 [CMUdict](https://github.com/cmusphinx/cmudict) 词典数据和本机 Kokoro 的英文词表生成。数据的许可原文在 assets/CMUdict-LICENSE.txt。生成后打包不需要安装词典库。

只有维护词典时才需以下步骤。将 [cmudict 1.1.1](https://pypi.org/project/cmudict/1.1.1/) 的 wheel 放到 .work。准备与本项目一致的 Kokoro 完整模型目录，其中应有英美两份原始词典和 tokens.txt。脚本只读取压缩包内的字典和对应许可，校验摘要后生成补充文本。可用 --model 指定模型目录，用 --out 写入临时文件夹做对照。

~~~powershell
& $py tools\english_lexicon.py .work\cmudict-1.1.1-py3-none-any.whl --model D:\SherpaONNX-TTS\kokoro-multi-lang-v1_1
~~~

## 两款可选普通话音色的英文读法

发布包带有小雅、超文使用的文本规则。对应声音需用户自行导入。若从未修改的上游语音前端制作相同发布包，可在构建机的源码目录执行下列操作。标准安装无须执行。

```powershell
& $py tools\piper_terms.py prepare
& $py tools\piper_terms.py apply
& $py tools\piper_terms.py check
```

`prepare` 在 `.work/piper-terms` 生成预览和原词典备份。`apply` 仅在两处词典都符合预期、没有其他同名规则时更新。`check` 只做校验。必要时用 `restore` 恢复两处原词典及原先没有补充规则的状态。如在其他位置维护语音资源，命令末尾可加 `--tts` 选择资源根目录。更改前退出使用这些音色的程序，改后按下文重建发布目录与清单。只改已安装发布目录内的词表会令原始清单核验报告差异。

## 测试

收音回归可运行 `tests/test_pause_control.py`、`tests/test_wake_modes.py` 和 `tests/test_capture.py`。打包后的 `--check --gui` 也检查滑块、自动与手动值、四档匹配、同音呼叫、系统字体和设置隔离。

朗读协议测试使用模拟会话，不向真实会话发消息。运行 `tests/test_phrasing.py`、`tests/test_word_focus.py`、`tests/test_new_controls.py`、`tests/test_codex.py` 可检查分组与强调、三项会话规则的开关、取消和会话切换。打包后的 `--check --gui` 还会核对指南文件、双语路径和未选择会话时的按钮状态。

以下按完整开发工作区编写，均在根目录运行。用上一节的 $py。涉及预装音色、试听文件、评测语料或完整报告的测试依赖相应的本机资源。发布包仅提供两种通用声音，不包含这些评测材料。每次只运行一项涉及声卡或显卡的测试，避免干扰计时。测试会覆盖同名报告。

~~~powershell
& $py -m pytest -q --basetemp .work\pytest tests
& $py tools\verify_install.py
& $py tools\check_catalog.py
& $py tools\check_themes.py
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\test_startup.ps1 -Mode all
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\test_exe.ps1
~~~

- verify_install.py 校验语音文件、插件摘要和可选组件。附加 --release 指定解压目录，再加 --stock 可只检查基础包。
- 本机校验完成后，用 make_voice_index.py 从当前启用的插件生成 docs/VOICES.md。表格包括默认隐藏的联网入口，每行给出中英文名、音色编号和实际文件名。交付校验会把表格与已安装插件逐项重比。此表只保留在本机开发目录。
- check_themes.py 离屏渲染界面并检查文本对比度。screenshot.py --themes 导出示例会话和外观截图。它们不读取真实会话正文。
- test_startup.ps1 使用 EXE 只读连接会话列表、检查虚拟设备回调与界面，分别使用自动和强制 CPU 模式。自动模式在内存不足并实际改用 CPU 时记录回退。这两个批量脚本显式传入 --adaptive-memory 保护测试主机。单次 --check 省略这个选项时与首次安装一样，关闭自动调整。test_exe.ps1 逐个启动独立程序，使用模拟输入、固定回复和虚拟播放时钟。所有 --check 测试都不会导入 PortAudio，不打开真实设备，不给用户会话发送消息。
- 本次更新的离线测试可在开发目录运行 `reports/check_memory.py cpu`、`reports/check_memory.py dialog` 和 `reports/check_memory.py transitions`。前两项分别跑开关两种状态的 EXE，后一项对真实模型提供模拟的内存读数。用 `reports/profile_memory.py kokoro:3` 分阶段测量进程私有内存。用 `reports/chrome_capture.py --local-playback --wait 40` 会启动独立 Chrome、实际播放一次本地合成视频并在停止收音后再播放一次。使用空白测试配置，不读取个人标签页，不提交会话。评估脚本和个人测量数据仅在开发目录。
- 连续测试多个音色时可用 test_exe.ps1 -WaitForHeadroom 60。每轮启动前最多等 60 秒，给系统时间回收上轮进程资源。提前继续的条件为物理余量至少 2,950 MiB、提交余量至少 7,900 MiB。到时照常运行并记录实际余量。程序仍按自己的门槛选择 CPU 或 GPU。等待在启动前，独立记录，不计入语音耗时。省略参数可测连续启动的负载。
- check_ownership.py 在临时配置中用三个独立客户端检查会话占用、切换、释放和互不干扰。check_app_audio.py --virtual-only 是单独的系统集成测试，会真实打开非默认 VB-CABLE 设备并运行带测试音的进程。仅在该设备无人使用时单独运行。测试不能代表微信或会议软件的真实通话效果。
- check_paced.py --prepare 在 .work 生成固定合成输入。随后运行 check_paced.py --prerecorded --output paced-repeat.json kokoro:3。加 --casual 可测日常模式。它每 10 ms 推入语音，经正式端点、识别、控制器和静音播放队列，扣除模拟服务等待，计算到首个有声样本的设备时间。默认输入设备延迟为 22 ms，可用 --input-ms 覆盖。内存余量过低时停止并标明未完成。
- 同一份固定输入再用 check_paced.py --prerecorded --reserve-gpu --output paced-game.json kokoro:3 运行，可验证“为游戏留出显卡”。它会在语音引擎首次加载前启用该设置。每句记录进程实际 CPU 时间、整轮经过时间和结束时内存。首音延迟只包含开口之前的时间，整轮测量还包含输入和完整播放。比较不同模式时先确认 input_sha256 一致。
- check_catalog.py 逐个合成离线音色。check_address.py、check_noise.py、check_speaker.py 分别检查呼叫、噪声和说话人筛选。首次运行声纹测试会下载官方评测录音。samples.py、make_waveforms.py、test_samples.py 依次生成和验证个人试听页。试听页检查还需要测试环境的 Qt WebEngine。生成过程中如果内存紧张，工具先释放闲置合成器。再次触发保护时可稍后用 samples.py --resume 继续。复用已完成的录音需要同时匹配语音代码、音色、文本和 WAV 文件摘要。
- test_compare.py 在含本机评估素材的工作区检查 36 段 A/B 音频的校验值、文字、切换和评分。两款网页测试默认静音。Windows 上开始渲染前会先检查本机命名管道。若提示 WinError 5 并返回 3，当前环境不允许该进程间通信，网页测试尚未执行。请使用允许本机管道的普通 Windows 终端。不要关闭 Chromium 沙箱或系统错误提示。桌面客户端不使用 Qt WebEngine。
- 公开录音对比采用 [Google FLEURS](https://huggingface.co/datasets/google/fleurs)。fleurs.py --download 获取固定版本的部分测试语料，在项目临时目录中校验和准备。随后执行 check_capture.py、check_pauses.py，按全段录音与自动切分分别统计字符错误率。
- **真实请求会占用 Codex 额度。** probe_codex.py --live 验证专用会话的二次连接。check_conversation.py --turns 5 --output casual-repeat.json 在隔离测试对话内发送固定问题，--model 可指定当前账户可用的模型，--fast 仅为测试轮次请求快速档。

## 制作开发者发布包

个人完整库、私有插件与原始模型不在 Source 中。以下步骤供已准备好完整开发工作区的维护者使用。只重建 EXE 时可跳过本节。打包之前应核对所有组件的许可、版本与来源。

~~~powershell
& $py tools\stage_codex.py
& $py tools\collect_notices.py
& $py tools\release.py --stage
& $py tools\verify_install.py --release release\MayonakaVoice --stock --output installed-portable.json
& $py tools\check_portable.py --label stock
& $py tools\check_first_run.py
& $py tools\check_components.py --install-test
& $py tools\check_portable.py --full --adaptive-memory --cross --plugins niao:geping piper:amy rvc:luka profile:yukari sovits:milky_green gsv:yuezheng_ling bvp:kobe rvc:tianyi --label adaptive-a
& $py tools\check_portable.py --full --adaptive-memory --cross --plugins rvc:miku gsv:cinderella_cn gsv:worldfood_cn kokoro:0 cast:keqing fanchen:0 melo:0 yue:0 --label adaptive-b
& $py tools\check_portable.py --full --gpu --cross --plugins niao:geping piper:amy rvc:luka profile:yukari sovits:milky_green gsv:yuezheng_ling bvp:kobe --label full
& $py tools\check_portable.py --full --gpu --cross --plugins kokoro:0 cast:keqing fanchen:0 melo:0 yue:0 rvc:miku gsv:cinderella_cn gsv:worldfood_cn --label extended
& $py tools\release.py
~~~

stage_codex.py 核对官方 Windows x64 npm 包摘要。collect_notices.py 准备第三方声明。check_components.py --install-test 实际下载并验证缺失的可选组件，约 2.61 GB，保留于 .work 下。check_portable.py 在包含中文和空格的临时目录以空账户和精简 PATH 启动程序，逐个复制、试读和移除插件。它模拟迁移，不会代替另一名用户完成登录。

空白账户的迁移测试会清除子进程继承的 Git 和 SSH 环境变量，只允许 Git 访问本地文件，避免首次启动检查可选插件目录时弹出登录窗口或占用临时配置。此限制只在测试副本中生效，正常使用时保留用户自己的 Git 配置。

迁移测试逐个比对文件的字节数和 SHA-256。优先使用上述下载测试目录。若临时副本已清理，可以从 D 盘开发机的已装组件复制摘要相同的文件。程序运行前再次校验独立目录。报告里的 component_sources 分别列出下载测试目录、本机组件和基础包提供的数量。此步骤只能验证迁移，不计作重新下载成功。

基础包测试沿用首次启动的默认值。上述 adaptive-a、adaptive-b 两组开启自动内存调整，加载可选语言组件，强制使用 CPU。在安装了 GPU 组件的环境另做 --gpu 组。示例中的插件编号仅供有这些文件的维护者使用，发布 ZIP 不附带它们。check_portable.py 会核对实际加载策略并检查退出后有无残留的临时模型索引。测试进程单独监测系统余量。提交余量低于 1,320 MiB 或物理余量低于 340 MiB 时会停止自己启动的副本。这两个保护值只约束开发测试。

check_frozen.py 静态查找 Runtime 下外置 Python 组件的标准库引用，与生成的 EXE 内嵌模块、启动库和二进制扩展逐项比对。release.py 准备好目录后会自动调用这一步。检查不执行外置源码，也不覆盖动态拼出的模块名或二进制依赖，因此仍需实际运行。日语音色转换要额外验证 OpenJTalk 和 Pydantic 在空白 PATH 下的延迟导入。只测试基础语音的日文朗读无法覆盖该路径。

check_first_run.py 在另一份空白配置中无参数启动正常 Windows 图形界面。它通过可执行文件的完整路径确认窗口归属，检查主窗口和安装登录窗口，再采样空闲资源并关闭测试副本。结果写入 reports/first-run.json。内存和 CPU 采样只计入测试 EXE 进程组中的同名程序，不包含 Codex 子进程。测试不会发起登录或语音会话。清理仅限 .work 中刚生成的独立目录，遇到重解析点会停止清理。

release.py 仅从白名单组装文件。它拒绝意外文件、凭证、个人资料、原始录音和额外音色，核对本机版与发布版 EXE，再逐个解压校验 ZIP 成员并生成 SHA-256。本版的完整工程另用 reports/check_update.py 交叉核对当前程序、测试记录、ZIP 和手册。操作顺序见开发目录 reports/REPRODUCE.md。仅用发布 ZIP 重建程序时，无需个人测量资料。

## 可选的扩展回归

早期的 tools/check_delivery.py 要求所有历史专题测量都来自同一版本。在完整开发工作区重做这一整组实验时，先完成声库、虚拟设备、占用互斥和试听页检查。准备一次固定输入，在同一源码和同一份录音上依次执行下列三项。

~~~powershell
& $py tools\check_paced.py --prerecorded --output paced-final-work.json kokoro:3
& $py tools\check_paced.py --prerecorded --casual --output paced-final-casual.json kokoro:3
& $py tools\check_paced.py --prerecorded --reserve-gpu --output paced-game.json kokoro:3
~~~

在有权使用的测试账号上，单独进行两轮独立的真实会话检查。例子使用当前账号提供的低推理强度模型。请按实际可用模型调整两条命令，保留同样的模型、问题和音色。快速档可能消耗更多额度。不要使用正在进行的工作会话。

~~~powershell
& $py tools\check_conversation.py --turns 10 --model gpt-6.3-astra --fast --output casual-current.json
& $py tools\check_conversation.py --turns 10 --model gpt-6.3-astra --output casual-default-current.json
& .\tools\test_exe.ps1 -Report ui-gpu-replay -WaitForHeadroom 150 -Voices @('rvc:tianyi','rvc:miku','rvc:miku_soft')
~~~

最后一条命令在虚拟设备上单独复测洛天依和两个版本的初音，允许程序按内存余量自行选择 CPU 或 GPU。超时结果也会保存。check_delivery.py 返回 0 表示各项达标，1 表示验证失败，2 表示功能检查通过但延迟或连续性仍有超标记录。保留原始报告，避免把部分通过写成全部达标。

更新可迁移版的任何文件后，须重新准备暂存目录和空白账户测试。程序源码与插件版本会影响检查记录，重新封装同一编号的音色后应使用 --retry 或全量回归。详见[技术说明](TECHNICAL.md)和[插件格式](VOICE-FORMAT.md)。
