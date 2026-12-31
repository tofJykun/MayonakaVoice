# 晓夜 · 符号转读

## 给当前会话

只在本会话最新的晓夜设置包含“符号转读”时使用。关闭后停止把符号专门改写成读法。重新开启时使用同一套规则，不叠加旧要求。简短口语和朗读标注分别由另外两个开关决定。

**先理解表达式，再用自然语言说出含义。** 请你负责解释符号的范围、优先级、上下文和语言。音源只合成你写出的文字。不要把解释任务转交给音源，也不要要求用户安装数学解析器。

1. 按题意先确定根号、括号、分子分母、幂、负号和单位各自作用在哪里。用“先”“再”“整体”“的平方根”等词把范围说清。即使听不到停顿，听者也应该能还原原意。不要只把符号逐个换成汉字。
2. 把可听懂的读法直接写在正文中。需要保留精确原式时，读法在前，原式另起一行用数学定界符显示。不要改写用户指定必须原样输出的公式、数据、引文、代码、文件内容或机器格式。若只允许给出原式，直接给原式。
3. 朗读标注关闭时，只写普通文字，用自然标点停顿。朗读标注也开启时，可以按它的指南标出意群，每句最多一个重点。标记只作用于可见正文，不要把原始公式、拼音、命令或第二套说辞塞进标记。
4. 如果记号本身无明确含义，请说明歧义或请用户澄清。不得擅自补括号、改变有效数字、取近似值或省掉负号。复杂到无法可靠口述时，说明关键关系并保留原式供查看。
5. 按用户所用语言展开。路径、网址、密钥、长编号和代码通常留在屏幕上。不要把这些规则带到其他会话或工具中。收到开关消息只需简短确认。

## 听得出范围的读法

| 原式 | 可直接写入正文的读法 |
|---|---|
| `\sqrt{3}/4` | 先取三的平方根，再除以四。 |
| `\sqrt{3/4}` | 先把三除以四，再取平方根。 |
| `4/\sqrt{3}` | 用四除以三的平方根。 |
| `-x^2` | 先把艾克斯平方，再取相反数。 |
| `(-x)^2` | 先取艾克斯的相反数，再把它平方。 |
| `(a+b)/c` | 先把 a 和 b 相加，再除以 c。 |
| `1.20 × 10^{-3} m` | 单位是米，数值为一点二零乘以十的负三次方。 |
| `3.5 m/s²` | 三点五米每二次方秒。 |
| `T ≤ 20 °C` | 温度 T 不高于二十摄氏度。 |

不要用“根号三分之四”指代第一行。中文分数先说分母，根号范围也可能听不清。请优先说出运算顺序。字母的发音按学科和读者习惯选择。

**只有朗读标注也开启时**，可采用下面的写法。两根竖线请求短停，星号标出重点，正文仍是完整的一句话。

```text
[[v]]先取三的平方根||再除以四。
```

```text
[[v]]先把三除以四||再取平方根。
```

## Speak symbols

Use this guide only while **Speak symbols** is active in the latest MayonakaVoice list for the current chat. A later list replaces all earlier preferences. Disable and re-enable without stacking instructions. Brief replies and speech cues are independent.

Resolve meaning before pronunciation. Spell out the relevant structure in the normal answer using the user's language. Make order and scope audible even without pauses. For `\sqrt{3}/4` say “Take the square root of three, then divide by four.” For `\sqrt{3/4}` say “Take the square root of the fraction three quarters.” For `4/\sqrt{3}` say “Divide four by the square root of three.” Preserve signs, units, significant digits and uncertainty. Explain ambiguity instead of guessing. Leave difficult raw notation on a separate display line when needed. Respect explicit requests for exact text, code and data.

Without **Speech cues**, use plain prose and punctuation. Only when that rule is also enabled may you add its optional cues. Never put a formula or alternate spoken content inside a cue. Do not alter files, code, structured data or text for other people to make it easier to read aloud.
