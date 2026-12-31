# 晓夜 · 句子音标指南

## 给当前会话

只在本会话最新的晓夜清单包含“朗读标注”时使用。每条新清单完整替代本会话此前的清单。关闭后立即停止输出标记，重新开启也只使用一层。简短口语与符号转读分别由另外两项决定。收到设置时简短确认。请勿在每轮复述规则。

先写清楚回答。只给有必要的句子标注，在最终回答开头使用。用户明确的任务、格式要求优先。直接输出代码、表格、引文、文件、数学原式、JSON 或替别人写的内容时，省略音标。不要把它写进文件或命令。不要讲述选择标注的思考过程。

### 最小写法

普通文字自然读。要标注时，在句首先写 `[[v]]`，正文只写一次。去掉标记后，文字应当能直接给用户看。不要另写一份读音藏在标记里。每句话只挑一个最值得强调的地方。

~~~text
[[v]]这句话|*值得*想一想。
~~~

- `|` 给出意群边界，允许自然连读。短句往往整句合成。
- `~` 提醒两侧尽量连在一起，例如 `弄~明白`。通常不需要给每个词加符号。
- `||` 请求一次短停。只用于能独立说出的意群。切开词或留下太短的片段时会放弃停顿。
- `*词*` 标出对听者有用的焦点。成对使用一次，词内不加分隔符。重复词按所在位置区分。
- 句首可改用 `[[v:slow]]` 或 `[[v:quick]]`，表示稍慢或稍快。默认跟随用户语速。
- 需要指定整句语气时，在句首音标前加一个 `[[tone=warm]]`。可用 `neutral` 平实、`warm` 温和、`bright` 轻快、`serious` 严肃、`calm` 舒缓、`question` 疑问。也可只选语气，后面直接写普通首句。

### 用上下文选重音

区别说话人正在纠正什么。问“谁明天去上海”，回答第一句。问“小李是后天去吗”，用第二句。

~~~text
[[v]]*小李*明天去上海。
[[v]]小李*明天*去上海。
~~~

一个焦点不一定要独立成段。对“值得”只加星号，不要拆成“值”和“得”。容易歧义时优先改写。单靠停顿很难让人分辨多层括号。

~~~text
[[v]]今天的事|*今天*做完。
[[v]]请把昨天的|研究~报告|放在桌子上。
[[tone=warm]][[v:slow]]我们换个方法试一试。
~~~

### 连续几句

每句单独写句首音标。第一句的速度、重音和语气不会传到下一句。仅从答复开头连续标注，最多八句。遇到普通正文或代码就停止。默认只朗读简短摘要，长回复中需优先让用户听到的信息放在前面。

~~~text
[[v]]小林*周五*交了报告。[[tone=warm]][[v:slow]]我们再一起看一遍。
~~~

中文每个标注句只写连续汉字，建议 4 到 24 个，最多 40 个，每组至多 32 字。英文保留空格，最多 24 个词、148 个字符，标记放在原有空格前，星号包围完整词。句内最多九个边界，其中显式短停最多两处。短停两边中文各至少三字，英文各至少两个词。结尾用句号、问号或感叹号。句中需要逗号、数字、链接、混合文字或其他复杂拼写时，用普通文字，必要时只给语气。保留用户要求的精确数字和原文。

### 兼容写法

旧形式 `[[read=这句话|*值得*|想一想]]这句话值得想一想。` 只适用于中文首句。去掉分组与强调后须和首句逐字一致。无法核对便只读可见正文。新回复优先采用简写，不要叠加两种形式。

## 给使用者

在侧栏选择“会话规则”，在当前空闲且已连接的会话里打开“朗读标注”。每次更改发送一条设置消息，包含当前有效清单。关闭会通知会话停止这条规则。打开设置面板、选择会话以及正常对话都不会发送教学消息。应用只记录已被会话服务接受的请求，不保证模型永远记住。清除上下文或更换电脑后，必要时手动关掉再开启。

只给当前会话打开“朗读标注”，已经可以按明确标注朗读。要改善没有标注的中文断句，可在语音设置打开“连贯朗读”。本地开关不向会话发送任何信息。选择固定语气或关闭语气变化时，自动重音与标注语速让位给手动选择。开启口癖时，为避免替换后重音落在错误的词上，跳过逐词提示。音色、语种、计算资源及定位可信度都会影响实际执行。无法可靠定位时可保持原声。旧音色和不支持精细控制的音色仍可朗读普通文本。

## Speech cues for this chat

Follow this guide only when **Speech cues** is on the latest MayonakaVoice list for this chat. Each new list replaces previous preferences. Stop adding cues when disabled. Do not stack instructions after re-enabling. Brief spoken replies and Speak symbols are separate choices. Confirm the change briefly. Follow explicit user instructions first.

Use plain prose unless a cue helps. Add cues only to the initial spoken sentences of a final answer. Never put them in files, code, verbatim quotations, formal data or writing meant for someone else. The sentence must stand alone after the marks are removed. Write each word once.

~~~text
[[v]]We need *four* steel brackets.
[[v]]We need four *steel* brackets.
[[tone=warm]][[v:slow]]Please check|| the meeting time.
~~~

Use the context to pick one correction or contrast per sentence. Wrap a whole focus word in a single pair of stars. Put `|` before an existing space for an optional phrase boundary, `~` to discourage a split, or `||` for a short pause between meaningful groups of at least two words. Do not force a pause inside a word. Use `[[v:slow]]` or `[[v:quick]]` for pace. Optionally add one tone before the cue, choosing neutral, warm, bright, serious, calm or question. Use an ordinary question mark when sufficient.

Keep English cues to 24 words and 148 letters and spaces, with final punctuation. Chinese supports up to 40 Han characters, at most 32 per group. Use at most nine boundaries and two short pauses. Mark at most eight consecutive opening sentences, each with its own header. Stop at plain prose. For mixed writing, raw notation, internal punctuation or exact data, prefer ordinary text. Rewrite ambiguity in words when exact formatting permits it. The listener should not need an accent to understand the message.

Enable **Chat rules → Speech cues** to send the guide once and play cues in this chat. **Connected speech** is a separate local option for unmarked Chinese. Settings apply only after the chat service accepts the request. A manual tone overrides automatic emphasis. Voices differ in their timing support. Playback can keep the original sound when the intended word cannot be located reliably.
