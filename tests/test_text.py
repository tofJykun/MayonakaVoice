from dot.speech_text import chunks, clean, correct, for_speech, pronounce, speech_plan, spoken_language


def test_markdown_and_paths():
    answer = "**成功了。** 见[说明](https://example.com/doc)。\n" + chr(96)*3 + "py\nprint(42)\n" + chr(96)*3 + "\n更多内容。"
    said = for_speech(answer)
    assert "成功了" in said and "说明" in said
    assert all(x not in said for x in ("http", "print", "更多", "**"))
    assert "secret" not in clean("打开 D:\\test\\secret\\script.py 查看。")
    assert for_speech(chr(96)*3+"sh\nrm demo.txt\n"+chr(96)*3) == "结果已显示在屏幕上。"


def test_boundaries_and_lengths():
    speech = for_speech("我会在下周三上午提醒你归还图书馆的两本参考书。")
    parts = chunks(speech)
    assert len(parts) >= 2
    assert not parts[0].endswith("归")
    assert "".join(parts) == speech
    assert len(for_speech("这是很长的回复"*80)) <= 73
    assert len(for_speech("First. Second! Third?").split()) == 2
    assert "Third?" in for_speech("First. Second! Third?",full=True)
    assert "3.14" in for_speech("Pi is 3.14. Next.")
    assert all("Pyth" not in p or "Python" in p for p in chunks("请把这几行英文 Python 代码转换为 Java 语言。"))
    assert chunks("请用 Python 检查代码。", converted=True) == ["请用 Python 检查代码。"]
    assert len(chunks("用 GPU 和 CPU 对比测试速度。",converted=True)) > 1


def test_autoregressive_reader_keeps_early_phrases_short_and_content_intact():
    for s, opening in (("这三个文件我都检查过了,目前还没有发现明显的问题。", "这三个文件"),
                       ("我会在下周三上午提醒你归还图书馆的两本参考书。", "我会在下周三"),
                       ("机器学习让计算机从数据中发现规律。", "机器学习")):
        plan = speech_plan(s, "gsv:sample", fast=True, preferred="zh", cross=True)
        assert plan[0][0] == opening
        assert "".join(x[0] for x in plan) == s
        assert all(v == "gsv:sample" and lang == "zh" for _,v,lang in plan)


def test_numbers_are_not_split_between_tts_invocations():
    for fast in (False, True):
        for semantic in (False, True):
            for num in ("10:30", "92.13%", "2026-12-30", "1.3.8", "3/5"):
                phrase = "请问现在" + num + "这个数字应该如何朗读呢？"
                parts = chunks(phrase, fast=fast, semantic=semantic, converted=True)
                assert "".join(parts) == phrase
                assert any(num in p for p in parts)


def test_glossary_and_technical_terms():
    assert "Python" in correct("拍散代码")
    assert correct("包裹已派送") == "包裹已派送"
    assert correct("重新整理", {"整理": "排序"}) == "重新排序"
    assert "G P U" in pronounce("这个GPU温度正常。")
    assert "P D F" in pronounce("Export PDF.")
    assert "Open" not in pronounce("OpenAI")
    assert "guidance" == pronounce("guidance")
    assert correct("用 get 提交这个文件") == "用 Git 提交这个文件"


def test_followup_chunks_bound_work_without_losing_words():
    assert chunks("这三个文件我都检查过了,目前还没有发现明显的问题。", converted=True)[0] == "这三个文件我都检查过了,"
    for answer in ("这三个文件我都检查过了，目前还没有发现明显的问题，可以继续。",
                   "我会在下周三上午提醒你归还图书馆的两本参考书。",
                   "今天天气很好适合散步"*3):
        text = for_speech(answer)
        parts = chunks(text, converted=True)
        assert "".join(parts) == text
        assert len(parts) >= 2 and max(map(len, parts[1:])) <= 16
    text = ("Please check the current directory and tell me whether the latest change "
            "affects the project. Save a short description with the proposed edits.")
    assert " ".join(chunks(text, converted=True)) == text


def test_cpu_conversion_keeps_short_phrases_and_whole_words():
    sentence = "这三个文件我都检查过了,目前还没有发现明显的问题,可以继续。"
    expected = ["这三个文件", "我都检查过了,", "目前还没有发现", "明显的问题,", "可以继续。"]
    for voice in ("rvc:miku", "sovits:milky_green"):
        plan = speech_plan(sentence, voice, fast=False, preferred="zh", cross=True)
        assert plan == [(part, voice, "zh") for part in expected]
        mixed = "请告诉我明天上午10:35之前能否运行Python并更新到3.12.4版本。"
        parts = [p for p, _, _ in speech_plan(mixed, voice, fast=False, preferred="zh", cross=True)]
        assert "".join(parts) == mixed
        assert all(any(word in p for p in parts) for word in ("10:35", "Python", "3.12.4"))
    assert len(speech_plan(sentence, "rvc:miku", fast=True)) < len(expected)


def test_short_mandarin_reply_does_not_render_the_last_particle_alone():
    for text in ("现在可以开始了。", "计划已经完成了。", "我可以重新打开吗？", "请在10:30提醒我吧。"):
        for voice in ("rvc:miku", "sovits:milky_green", "gsv:sample", "kokoro:3"):
            parts = [s for s, _, _ in speech_plan(text, voice, fast=False, preferred="zh", cross=True)]
            assert "".join(parts) == text
            assert len(parts[-1].rstrip("。？")) >= 2
            if "10:30" in text:
                assert any("10:30" in s for s in parts)


def test_no_speaking_incomplete_code():
    assert "token" not in clean("处理完成。\n"+chr(96)*3+"python\nprint(token)")
    assert "secret" not in clean("<think>secret</think>回答")
    assert for_speech("https://example.com/",english=True) == "The result is on screen."


def test_local_language_routing_and_speaker_selection():
    assert spoken_language("中文和 English 一起。")=="zh"
    assert spoken_language("我哋而家开始。")=="yue"
    assert spoken_language("好的。","yue")=="yue"
    assert spoken_language("Thank you.","yue")=="en"
    assert speech_plan("普通话。","rvc:tianyi")[0][1]=="rvc:tianyi"
    assert speech_plan("我哋今晚見。","kokoro:3")[0][1]=="yue:0"
    assert speech_plan("English text.","yue:0")[0][1]=="kokoro:0"
    jp=speech_plan(for_speech("こんにちは。元気ですか？"),"rvc:miku")
    assert len(jp)==2 and all(lang=="ja" and k.startswith("supertonic:") for _,k,lang in jp)
    assert speech_plan("안녕하세요.","openvoice:kobe")[0][1]=="supertonic:5"


def test_contextual_cantonese_lexicon():
    import pytest
    from dot.settings import TTS_HOME
    from dot.cantonese import _tokens, encode, lexicon
    if not lexicon(TTS_HOME).is_file():
        pytest.skip("Optional Cantonese plugin")
    reverse = {v:k for k,v in _tokens(TTS_HOME).items()}
    full = encode("一齊去邊度食飯？",TTS_HOME)
    assert full == encode("一齐去边度食饭？",TTS_HOME)
    ipa = "".join(reverse.get(x,x) for x in full)
    assert "ʦʰɐi˨˩" in ipa and "tou˨sɪk̚˨" in ipa and ipa.endswith("？")
    assert encode("Check PDF 123.",TTS_HOME) == "Check PDF 123."


def test_english_question_with_misheard_opening_and_complete_matching_tail():
    from dot.speech_text import transcription_options
    source="为了避 sunny tomorrow."
    other="Will it be sunny tomorrow?"
    assert transcription_options(source, other, "en") == (other, source)
    assert transcription_options(source, other, "zh") == (source, other)
    assert transcription_options("Which file?", "which file!", "en") == ("Which file?", "")
    assert transcription_options("请帮我查看", "", "zh") == ("请帮我查看", "")


def test_never_rewrite_mixed_inserts_actions_negation_numbers_or_conflicting_tail():
    from dot.speech_text import transcription_options
    for raw,alternate in [
        ("The first word is 文件", "The first word is Wen Jian."),
        ("Please translate 你好 into English.", "Please translate N Hao into English."),
        ("不要 save this file.", "Can I save this file?"),
        ("明天 check the temperature.", "Can we not check the temperature?"),
        ("明天 check the temperature.", "Can we check the pressure?"),
        ("明天 read this.", "Can you read this?"),
        ("请把 file here.", "Will you put the file here?"),
        ("明天 after 3 PM.", "Can we meet after 3 PM?"),
        ("明天 after five.", "Can we meet after five?"),
        ("为了避 sunny tomorrow", "Will it be 晴天 sunny tomorrow?"),
    ]:
        assert transcription_options(raw,alternate,"en") == (raw,alternate)
