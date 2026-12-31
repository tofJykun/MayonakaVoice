# MayonakaVoice 音色插件

## 添加、迁移与删除

1. 在主界面点击当前音色名，打开 **音色文件夹**。它指向当前安装使用的 `Voices`，不会要求将文件写入 Windows 系统目录。
2. 把一个完整的 `.voma` 文件复制进去。不要将文件解压、拆分或放入更深的子目录。等复制完成，再点 **重新扫描插件**。
3. 用中、日、英文名称或编号查找，选择试听语言。试听成功后点 **选用**。移动到另一台电脑时，先安装所需的公共组件，再复制同一文件。
4. 删除时，先切换到另一款音色，移走或删除对应文件，再重新扫描。复制错误时可移回备份。保留至少一个基础朗读声，便于在其他模型不可用时继续朗读。

本机默认位置是 `D:\SherpaONNX-TTS\Voices`。可迁移版默认位置是程序目录下的 `Runtime\SherpaONNX-TTS\Voices`。手动指定过模型路径时，以界面的文件夹按钮为准。不要直接覆盖整个 Runtime 目录。

**一个音色一个文件。** 公共模型、音素表和运行库由软件提供。小文件可能只包含音色特征、公共模型中的一行、服务编号和配置。大文件可带多张推理图。把文件名改成某位说话人的名字，不会改变音色或内部编号。

| 现象 | 处理方法 |
|---|---|
| 复制后没有显示 | 核对实际扩展名及所在目录。检查重复编号、损坏或复制未完成的文件。选中云端声音前，必须先开启相应服务。 |
| 同名声音重复 | 文件名不同也可能有相同的内部 ID。扫描按文件名排序，同一 ID 只载入首个有效文件，其余报冲突。把旧文件移出后再扫描。 |
| 只有某种语言无法朗读 | 检查语言组件、朗读语言、跨语言开关。可先试读原生语言。跨语言保留音色不负责翻译。 |
| 希望用自己的录音 | 点击 **从 WAV 创建**，选择可授权使用的单人清晰 PCM WAV。创建的是近似特征，和独立微调模型有区别。 |
| 拿到 .pth、.ckpt、.pt、.onnx 或演唱软件安装包 | 不能直接改后缀。需先确定架构、版本、授权、配套词典、采样率和说话人。加密或需要厂商授权的音源请使用官方工具。 |

## 文件结构 v1

程序通过 `dot/voicepack.py` 的 `write`、`read`、`Pack.verify` 和 `scan` 读写。以下信息供插件作者与维护人员使用。不要把任意来源的模型当成可信文件。摘要能检查内容是否改变，不能证明发布者身份、音色权利或自然度。

文件由一条 Protobuf 元数据记录和可选的二进制内容组成。首字节为 `0x72`，即字段 14、wire type 2。后接无符号 varint 长度和一条键值记录，字段 1 为实现中常量 `KEY` 的字节串，字段 2 为紧凑 UTF-8 JSON。键值记录上限 32,768 字节。读入时会重新生成规范头检查编码及长度。内容紧接元数据，无目录、脚本或解压步骤。只有单一 ONNX 图类型可以将完整文件直接作为 ONNX 模型打开。

所有文件都包括整数版本 1、唯一的 `id`、`kind`、`group` 和非空的中英文显示名 `zh`、`en`。ID 由引擎名、半角冒号、1 到 64 个小写字母、数字、下划线或减号组成。可选 `lang` 是 2 到 3 位小写语言码，`order` 控制组内顺序。分组和引擎均须在程序允许列表里。

| kind | 文件内容 | 主要约束 |
|---|---|---|
| kokoro | 510 × 256 个 float32 数值 | 522,240 字节。加载时只组合已经安装的行，其他占位行不含声音数据。 |
| profile | 共享模型的说话人编号或短参考特征 | 特征按 little-endian float32 编码，共 256 维，Base64 存入头部并附独立 SHA-256。 |
| onnx | 一个导出的 ONNX 图 | RVC v2，或已适配的 SoVITS、Piper 和角色模型。上限 512 MiB。RVC 支持 32、40、48 kHz。 |
| niao | 经适配的音节库 | 上限 128 MiB。面向已有音节拼接模型。 |
| gsv | 语义图后接声学图 | v2Pro 系列。32 kHz。用 semantic_bytes 划分两图，携带参考音素、语义编码、音节表和跨语言特征。上限 512 MiB。 |
| bvp | 压缩词典、上下文图、时长图、波形图 | BertVITS2pp，44.1 kHz。blocks 给出四段字节数，总和须等于 size。上限 640 MiB。 |
| service | 支持的在线服务条目 | 只能使用内置目录中的已知条目，不能指定任意网络地址、执行脚本或保存登录凭据。 |

带二进制内容的文件在头中记录 `size` 和内容的十六进制小写 SHA-256。多图包按顺序连起来计算一次摘要。打开列表只解析头部，首次真正使用时校验内容。文件大小、修改时间或文件标识变化会使原对象的校验失败，请重新扫描。加载多图包时按范围映射，推理程序不加载原始训练检查点。

### 可选朗读协议

旧音源可以直接读纯文本，默认由软件按兼容规则分组。新版可以在元数据中声明能力。以下是普通话音源的一种配置。

```json
{"speech_protocol":{"version":1,"languages":["zh"],"features":["tone","groups","focus"],"max_han":12,"focus_rate":975,"focus_gain":1060}}
```

- `version` 必须是整数 1，`languages` 为 `["zh"]`。`features` 为非空且无重复的能力列表。`tone` 接受语气，`groups` 支持按意群组织音素输入，`focus` 轻微强调含重点的片段且依赖 `groups`。
- 三个可选整数分别为短句优先连读的字数 8 至 16、强调时语速的千分比 930 至 1000、增益的千分比 1000 至 1120。缺省取示例中的值。它们不取代用户的语气设置。未知字段、越界值和错误类型会使该声明无效，软件拒绝导入该包。
- 声音包只能声明能力与数值边界。解释公式和选择焦点由会话完成。包内没有指南、命令、脚本或网址。三份指南由软件随附。用户在“会话规则”开启某一项时才给当前会话发送相应的文件路径，关闭时发送停止说明。普通对话不附加提示。

### 可选的词级定位

GPT-SoVITS 声学图可额外声明一个经过验证的小输出。要求同时存在上面的 `speech_protocol` 和 `focus`。只支持下列完整声明，禁止多余字段、布尔代替整数及其他输出名。

~~~json
{"speech_alignment":{"version":1,"output":"phone_attention","hop":640,"unit":"phone","head":0}}
~~~

声学图第一输出为 `waveform`，第二输出为 float32 张量 `[1, 2 × 语义序列长度, 音素数]`。每 640 个 32 kHz 样点一行。只对可靠的中文重音请求取第二输出，最多 600 行、81 列。不能确认边界就保留原声，不重跑声学图。该声明不会让普通单输出模型自动获得定位能力。无该字段的旧版音源不需要转换。其他引擎可以使用原生时长或保守的本地对齐，详见[句子音标设计](PROSODY.md)。

### 维护者验收

- 从已核实的源模型导出，保留上游作者、版本、许可、原件摘要、采样率和对照结果。导出依赖列在 `requirements-export.txt`，日常运行不需要安装 Torch。
- v2Pro 路径使用 `tools/v2pro_semantic.py`、`tools/v2pro_acoustic.py` 和 `tools/pack_gsv.py`。语义图须有与文件摘要匹配的有界缓存校验记录。BertVITS2pp 路径使用 `tools/bertpp_assets.py`、`tools/bertpp_text.py`、`tools/bertpp_acoustic.py` 和 `tools/pack_bertpp.py`。两者的训练权重都不随软件分发。
- 用 `tools/verify_install.py` 验证所有文件，用 `tools/check_catalog.py` 实际生成采样。后者的 `--retry` 只复用程序源码版本和音色元数据均未变更的成功结果。音量非零、回识别正确、声纹相近和盲听相似是四项不同的证据。
- 开发工作区的 `tools/accept_voice.py` 接受 `.work` 中已审查的文件、预期新 ID 和整文件 SHA-256。选择 `--add` 新增或 `--replace 旧ID` 替换。默认只核验。加 `--apply` 时在目标目录内校验临时副本，新增拒绝重复 ID 或文件名，替换会先保存并复核旧文件。回退文件保存在 `.work/retired`，文件名为旧文件的 SHA-256。基础声和联网服务不能走这条替换流程。
- 自行适配的 GPT-SoVITS 声音可以在头部标明 `approx: true` 和正整数 `training_clips`。选择器会标记“近似 / 待验证”。该信息由制作者声明，不能代替独立试听或来源许可。

### On another Windows PC

Open **Choose a voice → Voice folder**. Copy an intact `.voma` file into this folder, wait for the transfer to finish, and click **Rescan plug-ins**. Preview the language you plan to use, then choose **Use voice**. To remove it, select a different voice, move the file out and rescan. Install the optional language components if the target language needs them. Cloud entries require separate opt-in and your own account where applicable. A familiar name or an intact checksum does not establish who made a voice or how you may use it.
