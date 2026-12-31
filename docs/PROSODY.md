# VOMA Speech 1 的句子音标设计

## 一句话里有哪些信息

“谁明天去上海”和“小李后天去上海吗”可以有完全一样的文字答案。对前一个问题，听者需要确认人名。对后一个问题，听者更关心日期。可以分别写成 `[[v]]*小李*明天去上海。` 和 `[[v]]小李*明天*去上海。`。屏幕都显示“小李明天去上海。”。朗读系统得到两个不同的目标位置。能否让听者正确辨认，还要实测。

这套简写记录的是一句话的朗读意图，覆盖连读、意群、停顿、焦点、速度和整体语气。它不能唯一指定说话人的每个发音、音高曲线或呼吸。IPA 主要标记语音单位，这里另加句子层的组织信息。它是一项有版本的应用协议，没有宣称为语言学标准。

| 层次 | 例子 | 负责方 |
|---|---|---|
| 意义与口读文字 | 把根号范围说清，把“先”“再”写进正文 | 会话根据上下文决定，见[符号转读](SYMBOL-READING.md) |
| 焦点和节奏 | `*明天*`、`弄~明白`、`先把三除以四\|\|再取平方根` | 会话按[朗读标注](VOICE-GUIDE.md)写出，有需要才标 |
| 本地执行 | 对照屏幕文字、保护词内连接、检查切段长度、尊重固定语气 | 应用在送入音素前端之前执行 |
| 声学实现 | 在可靠的时段加轻重音，或在解码前微调元音时长 | 由音源能力、语言与模型中间量决定 |

三个会话选项相互独立。“简短口语”决定先讲什么、讲多长。“符号转读”决定如何准确说出特殊内容。“朗读标注”给出说法。只在用户改变对应开关时发送一次当前会话的完整有效清单。普通对话没有额外教学回合。解析和合成不依赖另一个在线模型。

## 为什么这样分工

[SSML 1.1](https://www.w3.org/TR/speech-synthesis11/)分别描述发音、停顿、强调和韵律。[ToBI](https://www.ling.ohio-state.edu/research/phonetics/E_ToBI/)和[普通话韵律标注研究](https://www.isca-archive.org/speechprosody_2002/li02_speechprosody.html)给出了分层标记的思路。这里用少量字符承载会话能可靠提供的意图，保留普通中文和英文原文。标注长度很短，支持从最终回复的文本流中读取。

[普通话停顿听辨研究](https://www.isca-archive.org/speechprosody_2006/chu06_speechprosody.html)表明短语内部切断与合法边界的影响不同。因此单竖线给出候选边界，不强迫静音。双竖线请求短停，不能越过“值得”等保护范围，也不能把一两个字孤立成一个合成请求。疑问、重音和普通话字调相互作用，参考[普通话字调与焦点研究](https://www.homepages.ucl.ac.uk/~uclyyix/yispapers/tone_focus.pdf)。简单地把所有重点字调高，可能改变听者感知的字调。

[数学口读听辨实验](https://www.isca-archive.org/speechprosody_2014/phelan14_speechprosody.pdf)提示复杂表达式只凭停顿很难消除歧义。先把运算关系写成词，停顿只作辅助。譬如 `\sqrt{3}/4` 说“先取三的平方根，再除以四”，而 `\sqrt{3/4}` 说“先把三除以四，再取平方根”。“根号三分之四”通常表示四除以根号三，和这两种意思都不同。原式可以另外留在屏幕上。没有明确口读时，本地跳过可识别的原始数学行，无法通读时提醒看屏幕。未加定界符的所有数学记号无法保证被检测。

[CAST 对照测试](https://www.isca-archive.org/interspeech_2026/turetzky26_interspeech.html)将相同文字放在不同语境，分别考察选词和实际发声。[音频语言模型对焦点的理解实验](https://aclanthology.org/2026.findings-emnlp.1884/)发现不同系统听辨能力存在差异。因此可以让会话决定需要纠正哪一个词，不用模型自评代替人耳。当前应用不上传用户录音进行多模态评审。

## 从文字到音频

1. 解析器只看最终回答开头的约定首部。短格式逐句去掉标记，保留前后完全一致的可见文字。连续标注最多八句。旧版 `[[read=…]]` 要求标注内容与首句逐字相同。对用户消息、正文中的代码和引用不搜索标记。
2. 文本先做显示与语音分流，再用用户选择的语种、音色和朗读长度生成播放计划。口癖可能增删文字，因此开启口癖时跳过位置提示。固定语气与关闭自动语气的选择始终优先。工作模式可以提前算首段，缓存键包含焦点位置。日常模式只朗读足够稳定的最终回答片段。
3. “连贯朗读”单独控制未标注中文。共享词典取最小代价的词序列，有限的动补和“把、将”结构进一步保护部分词组。在候选边界中用动态规划平衡首段等待、语义分组、停顿位置与片段长度。默认优先整读十二个汉字以内的短句。单竖线不会映射成一个新的推理任务。只有确认可切的短停才拆段，并把已存在的尾部静音计入约 145 毫秒的目标。设备缓冲、模型内部静音和下一段开头都会影响听到的实际停顿。
4. 英文按完整词选择边界。只标重音或语速时优先沿用无标记时的分段，若原切点会截断重点词组才重新规划。原有空格仍在，焦点须包含完整单词。对“今天的事今天做完”这类很短的重复时间短语，两侧至少各有四字、词界合法且没有连接或跨界强调时，允许在后一个时间词之前分开，降低模型重复前几个字的概率。普通话和英语以外的普通文本仍能朗读。中文专用时序信息不会套到其他语言上。
5. 系统不会为了语气再向会话索取一次解释。出现文本不符、语言不支持、低置信或时间不足时允许放弃某项控制。文字与可读性优先。

## 模型中哪些数字有可解释的单位

网络内部的某个权重没有天然的“温柔度”单位。能直接解释的是采样率、模型给出的帧时长、可检查的概率分布和落在具体样点上的增益。每种引擎分开验证。

### GPT-SoVITS v2Pro

王青的可选双输出图额外导出 [MRTE 交叉注意力](https://raw.githubusercontent.com/RVC-Boss/GPT-SoVITS/6d51ffceafbf240145619af4c92408a6e54b7924/GPT_SoVITS/module/attentions_onnx.py)中已计算的一头。导出图和包头比同音色的基础协议版合计增加 323 字节。普通文本只取波形，有合格目标时才取小张量。没有第二个模型，也不重跑声学图。

每 640 个 32 kHz 样点对应 20 毫秒。将每个汉字的两个音素概率相加，在对数概率上求一条逐帧保持或前进一字的单调路径。这个思路可与[单调对齐研究](https://proceedings.neurips.cc/paper/2020/hash/5c3b99e8f92532e5ad1556e53ceea00c-Abstract.html)对照。注意力是定位线索，不直接表示重读力度。边界模糊、跨度异常、内部长停或文本归一化改变位置时保持原声。可执行时只调整目标词可信区域，保留两端各 18 毫秒，最长 65 毫秒渐入渐出，倍率 1.06 相当于最高约 0.51 dB。目标外的原生样点不改。之后若选择全句变速或变声，最终样点不能再按同一位置比较。详见[包格式](VOICE-FORMAT.md)。

### BertVITS2pp

[时长预测器](https://raw.githubusercontent.com/KdaiP/BertVITS2pp/f39efda665ac435dae77c0711df3111d72a4ce7b/models/duration_predictor.py)给出的时长与文本上下文表示用途不同。本实现按原有音素序列而非 BERT 子词索引定位。每帧为 512 个 44.1 kHz 样点，约 11.61 毫秒。仅针对普通话韵母和英语主要重读元音，在预测时长为 3 至 32 帧时给每个合格元音增加一帧，达到 18 帧时增加两帧，整段共不超过四帧。先生成原始潜变量，再依照同一音素的分布抽取新增帧，保留原始帧的随机样本。声码器有上下文范围，邻音仍可能发生改变。短音、拼读歧义与对齐失败会放弃调整。不会改写原始模型文件。

[Joly 等的时长控制实验](https://www.isca-archive.org/ssw_2023/joly23_ssw.html)测试了在已有音素时长模型中延长强调词的做法。其语言、发音人和听者与本项目不同。这里限制了改动时长，避免把每个元音都拉长。一个短语只有一个单词时，无法突出它相对于其他词的位置，此时允许放弃该词的局部控制。

### 两款通用声和其他音源

通用男女声共用已有的识别器，只有明确标重音时才尝试对短句做一次本地定位。对照识别词和屏幕原句，匹配整个序列及边界后才在目标词内部用平滑包络轻微增强。定位请求最多等 350 毫秒。识别器没有预热、余量不足、处理超时或错字都可保持原声，不为此另开模型。不同说话人、语速和数字写法会影响定位成功率。

其他音色按能力退到所在短语的语速与增益调整，不能承诺每个词都能单独强调。在线服务不走本地词级音频控制。所有音源都可接受普通文字。模型包只声明支持的能力与安全范围，不包含会话指令或执行脚本。

## 怎么判断有效

同一个音色和正文分别做默认纯文本、本地连贯朗读及显式音标，交替顺序。分别测首段 PCM、整句墙钟、进程 CPU 时间、独立进程私有提交峰值与工作集峰值。回识用于发现漏字、错字、数字和否定异常。比较对齐范围、波形、停顿、时长和音量可以验证是否执行了操作。

是否自然、是否能恢复问题中的焦点，需要隐藏组别的听辨。先在未知条件下选择听到的意思，可以选不确定。之后在不显示版本的情况下比较默认与音标两条录音，选择更自然的一条或无差别。最后可以在同句对照里查看三个版本。没有真人结果时不报告主观胜率。个人音色和这些试听只保留在制作电脑，发布版携带相同的应用代码及两款通用音源。

## English summary

The chat writes the spoken words and intended emphasis. The application validates the cues against visible text, plans phrases, and selects a supported control. VOMA Speech 1 accepts optional focus, phrasing, join, pause, pace and tone hints. It does not uniquely encode a waveform. See [Speech cues](VOICE-GUIDE.md), [Speak symbols](SYMBOL-READING.md) and [Brief spoken replies](BRIEF-REPLIES.md).

Timing can come from an optional single attention head in an aligned GPT-SoVITS package, native phoneme durations in BertVITS2pp, or an exact local transcript from the already loaded recognizer for stock voices. The last path has a 350 ms wait limit. Uncertain timing can leave the audio unchanged. Other voices may emphasize a whole phrase. No extra chat turn is needed for synthesis. Machine readback and waveform changes cannot establish that listeners heard the intended meaning.
