"""Packaged diagnostics. No live audio devices and no message submission."""
import argparse
import json
from pathlib import Path
import sys
import traceback
from time import perf_counter as clock


def run_check(argv):
    from .settings import ROOT
    p = argparse.ArgumentParser()
    p.add_argument("--check", action="store_true")
    p.add_argument("--voice",default="kokoro:3")
    p.add_argument("--audio", action="store_true", help="Exercise the virtual queues only")
    p.add_argument("--codex", action="store_true")
    p.add_argument("--gui", action="store_true")
    p.add_argument("--exercise", action="store_true", help="Offline interaction test with muted output")
    p.add_argument("--startup", action="store_true", help="Read the live chat list during normal, muted window startup")
    p.add_argument("--languages", action="store_true", help="Exercise automatic local language routing")
    p.add_argument("--speaker", action="store_true", help="Verify a temporary protected speaker profile on synthetic speech")
    p.add_argument("--portable", action="store_true", help="Check isolated paths and both stock speech profiles")
    p.add_argument("--cross", action="store_true", help="Run the same selected voice in four languages")
    p.add_argument("--adaptive-memory", action="store_true", help="Exercise opt-in memory thresholds")
    args = p.parse_args(argv)
    from . import runtime as resources
    resources.configure_speech(adaptive_memory=args.adaptive_memory)
    from . import audio as audio_backend
    audio_backend.use_virtual_audio()
    dest = ROOT / "reports"
    dest.mkdir(exist_ok=True)
    tag = args.voice.replace(":","-")
    if not tag.replace("-","").replace("_","").isalnum():
        return 2
    path = dest / (("check-ui-" if args.exercise else "startup-" if args.startup else "selftest-")+tag+".json")
    report = {"ok":False,"packaged":bool(getattr(sys,"frozen",False)), "voice":args.voice,
              "audio_backend": "virtual", "adaptive_memory": resources.adaptive_memory_enabled(),
              "memory_limited": resources.memory_limited()}
    if args.portable:
        import faulthandler
        crashlog=(dest/"portable-trace.txt").open("w",encoding="utf-8")
        faulthandler.enable(crashlog)
    def record():
        path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    record()
    synth = player = client = window = rec = None
    start = clock()
    try:
        if args.portable:
            from . import paths, voicepack, dependencies
            cli = paths.find_codex()
            if not (ROOT/"portable.json").is_file() or not all(
                    x and x.resolve().is_relative_to((ROOT/"Runtime").resolve())
                    for x in (paths.TTS_HOME,paths.ASR_HOME,cli)):
                raise RuntimeError("The test installation is not isolated from this computer")
            packs,invalid = voicepack.scan(paths.TTS_HOME)
            report.update(standalone=True,installed_voice_count=len(packs),invalid_voice_count=len(invalid),
                          codex_exe=cli.relative_to(ROOT).as_posix(),core=dependencies.inspect(
                              paths.ASR_HOME,paths.TTS_HOME,full=False))
            if invalid or any(report["core"].values()) or args.voice not in packs:
                raise RuntimeError("Bad portable dependencies")
            record()
        if args.exercise:
            import os
            os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
            from main import make_app
            from .exercise import exercise
            exercise(report,args.voice,make_app)
            report["seconds"] = round(clock()-start,2)
            return 0 if report["ok"] and report["timing_pass"] else 1
        if args.startup:
            import os
            from time import sleep
            os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
            from main import make_app
            from .window import Window
            from .settings import Settings
            app = make_app()
            window = Window(Settings(voice=args.voice, adaptive_memory=args.adaptive_memory),
                            writable=False, silent_test=True)
            window.show()
            while not (window.loaded and window.warm):
                app.processEvents()
                if window.last_error or clock() - start > 100:
                    raise RuntimeError("The voice engine did not finish loading")
                sleep(.004)
            app.processEvents()
            output = window.ctrl.player
            report.update(cuda=window.gpu, session_list_count=window.sessions.count(),
                          connected=window.connected, codex=window.ctrl.codex.mode,
                          talk_enabled=window.talk.isEnabled(), idle=window.ctrl.job is None,
                          speaker_open=bool(output.stream and output.stream.active),
                          output_host=output.current.key.partition("|")[0] if output.current else "",
                          system_mapper=output.mapped)
            if not all(report[k] for k in ("connected", "talk_enabled", "idle")) or report["speaker_open"]:
                raise RuntimeError("Window not ready for the first conversation")
            window.lang.click()
            report["english"] = "talking" in window.talk.text()
            window.lang.click()
            report["chinese"] = "对话" in window.talk.text()
            report.update(ok=report["english"] and report["chinese"], seconds=round(clock()-start,2))
            return int(not report["ok"])
        if args.gui:
            def step(name):
                report["checking"]=name
                record()
            step("gui-import")
            from main import make_app
            from .settings import Settings
            step("qt-application")
            app = make_app()
            from .window import Window
            step("window")
            window = Window(Settings(voice=args.voice, adaptive_memory=args.adaptive_memory),
                            autostart=False,writable=False,silent_test=True)
            window.loaded = window.warm = True
            window.show()
            app.processEvents()
            report["gui_size"] = [window.width(),window.height()]
            # Offline fixture. Do not connect to a real chat in the guide test.
            from .reading_guide import request, RULES
            report["manual_guide"] = bool(not window.guide_button.isEnabled() and not window.cfg.session_rules
                                          and len(RULES)==3 and all(
                                              request(0,r.bit,en).count(str(ROOT/"docs"/r.file))==1
                                              and ".md" not in request(r.bit,0,en)
                                              for r in RULES for en in (False, True)))
            if not report["manual_guide"]:
                raise RuntimeError("Manual speech guide missing or active before session selection")
            from .dialogs import SettingsDialog
            dialog = SettingsDialog(window, window.cfg, lambda _cfg: None)
            if dialog.adaptive_memory.isChecked() != args.adaptive_memory:
                raise RuntimeError("Incorrect memory preference")
            if dialog.phrase_flow.isChecked():
                raise RuntimeError("Experimental grouping must start off")
            from .wake import WakeGate, MATCH_MODES, DEFAULT_MATCH
            from .fonts import windows_family, face
            if (dialog.pause.setting() or dialog.wake_match.currentData() != DEFAULT_MATCH
                    or not dialog.proactive.isChecked() or window.cfg.font_family):
                raise RuntimeError("Unexpected input or font defaults")
            report["system_font"] = windows_family()
            report["font_families"] = face().families()
            report["pause_range_ms"] = [dialog.pause.slider.minimum(), dialog.pause.slider.maximum()]
            if report["pause_range_ms"] != [200, 3000]:
                raise RuntimeError("Unexpected slider range")
            dialog.pause.slider.setValue(1200)
            dialog.proactive.click()
            report["wake_modes"] = [dialog.wake_match.itemData(i) for i in range(dialog.wake_match.count())]
            if tuple(report["wake_modes"]) != MATCH_MODES or not dialog.wake_match.isEnabled():
                raise RuntimeError("Missing wake modes")
            dialog.adaptive_memory.click()
            dialog.phrase_flow.click()
            dialog.save_settings()
            report["pause_saved_ms"] = dialog.cfg.silence_ms
            report["wake_match"] = dialog.cfg.wake_match
            if (dialog.cfg.endpoint_ms != 1200 or dialog.cfg.proactive or window.cfg.silence_ms
                    or not window.cfg.proactive or dialog.cfg.wake_match != "phonetic"):
                raise RuntimeError("New input controls did not save independently")
            calls = ("宵夜", "咲夜", "小叶", "萧晔")
            report["wake_calls"] = {name: WakeGate.from_settings(dialog.cfg).check(name, 0, 1).state
                                    for name in calls}
            if (set(report["wake_calls"].values()) != {"armed"}
                    or WakeGate("晓夜", mode="exact").check("宵夜", 0, 1).state != "ignore"
                    or WakeGate("晓夜", mode="relaxed").check("小，叶请读一遍", 0, 1).text != "请读一遍"
                    or WakeGate("晓夜").check("我想吃宵夜。", 0, 1).state != "ignore"):
                raise RuntimeError("Wake dictionary or matching failed")
            report["memory_control"] = (dialog.cfg.adaptive_memory != args.adaptive_memory
                                        and window.cfg.adaptive_memory == args.adaptive_memory
                                        and not dialog.cfg.reserve_gpu)
            from .delivery import phrases, read_guide, spoken_reply
            line = "这句话值得想一想。"
            cue = "[[tone=warm]][[read=这句话|*值得*|想一想]]" + line
            test_cfg = Settings(voice="gsv:example",casual=True,phrase_flow=True)
            spoken, tone = spoken_reply(cue,test_cfg)
            parts = list(phrases(spoken,test_cfg,fast=False,tag=tone,guide=read_guide(cue,test_cfg)))
            report["phrase_control"] = bool(dialog.cfg.phrase_flow and not window.cfg.phrase_flow
                                            and len(parts) == 1 and parts[0][0] == line
                                            and parts[0][3].name == "warm" and parts[0][3].rate < .95)
            test_cfg=Settings(voice="kokoro:3",phrase_flow=False,full=True)
            test_cfg._chat_cues=True
            sample="[[v]]这句话|*值得*想一想。[[v:slow]]先把三除以四||再取平方根。"
            spoken,tone=spoken_reply(sample,test_cfg)
            plan=list(phrases(spoken,test_cfg,fast=False,tag=tone,guide=read_guide(sample,test_cfg)))
            report["sentence_cues"] = bool([p[0] for p in plan]==[line,"先把三除以四","再取平方根。"]
                and plan[0][3].focus==(3,5) and plan[1][3].boundary_ms==145 and plan[1][3].rate<1.
                and "[[" not in spoken and "||" not in spoken)
            if not report["sentence_cues"]:
                raise RuntimeError("Explicit cues were not applied in the packaged runtime")
            if not report["phrase_control"]:
                raise RuntimeError("Phrase control or silent grouping failed")
            dialog.deleteLater()
            if not report["memory_control"]:
                raise RuntimeError("Memory toggle is not independent")
            if args.portable:
                step("setup-dialog")
                from .setup_ui import SetupDialog, ComponentDialog
                first = SetupDialog(window)
                if not first.check():
                    raise RuntimeError("Setup did not find the packaged speech engines or CLI")
                step("component-dialog")
                optional = ComponentDialog(first,paths.TTS_HOME)
                report["missing_languages"] = len(optional.packages)
                optional.reject()
                first.reject()
            window.hide()
            step("devices")
        import soxr
        import numpy as np
        from .engines import Synthesizer, Recognizer, detector, CUDA, so
        report.update(memory_limited=resources.memory_limited(), cuda_initialized=CUDA)
        from .audio import Player, devices, Endpoint
        from .speech_text import for_speech, speech_plan
        def chinese_phrase(message):
            part, key, lang = speech_plan(for_speech(message), args.voice, hint="zh",
                                          preferred="zh", cross=True)[0]
            return synth.speak(part, key, lang=lang)
        report.update(cuda=CUDA, engine=str(so.__file__).split("sherpa_onnx")[0][-85:],
                      input_devices=len(devices("input")), output_devices=len(devices("output")))
        record()
        rec = Recognizer()
        rec.warm()
        report["bilingual"]=rec.mix is not None
        synth = Synthesizer()
        x,sr = synth.speak("语音识别测试。", "kokoro:3")
        v = Endpoint(320)
        raw = np.pad(soxr.resample(x, sr, 16000),(5000,18000))
        for i in range(0,len(raw)-512,512):
            found = v.feed(raw[i:i+512])
            if found:
                break
        if not found:
            raise RuntimeError("VAD missed the test sentence")
        result = rec.decode(found[0])
        if not result.text:
            raise RuntimeError("ASR returned empty result")
        report.update(transcript=result.text,language=result.language)
        if args.portable:
            from .niao import syllables
            if len(list(syllables("你好"))) != 2:
                raise RuntimeError("Phonetic frontend failed")
            report["stock"] = {}
            for key in ("kokoro:3","kokoro:92"):
                signal,hz=synth.speak("语音识别测试。",key)
                heard=rec.decode(soxr.resample(signal,hz,16000))
                if not heard.text or float(np.max(np.abs(signal))) < .01:
                    raise RuntimeError("Silent stock voice "+key)
                report["stock"][key]=[heard.language,heard.text,len(signal)]
            report["loaded_rows"] = len(synth.speaker_map)
            if report["loaded_rows"] != sum(1 for p in packs.values() if p.meta["kind"]=="kokoro"):
                raise RuntimeError("Loaded a voice from outside the installed set")
            record()
        if args.speaker:
            from .speaker import Speaker, unseal
            verifier = Speaker()
            ref,ref_sr = synth.speak("你好，我是本机语音助手，今天想聊些什么？","kokoro:3")
            ref = soxr.resample(ref,ref_sr,16000)
            protected = verifier.enroll(ref)
            tick = clock()
            report["speaker_match"] = verifier.matches(ref,protected,.5)
            report["speaker_ms"] = round((clock()-tick)*1000)
            if not report["speaker_match"] or not np.isfinite(unseal(protected)).all():
                raise RuntimeError("Speaker filter failed its local self-test")
        record()
        chinese_phrase("开始测试。")
        if synth.converter:
            from .ort import runtime
            report["shared_runtime"] = runtime().version
            report["conversion_backend"] = synth.converter.engine
            report["conversion_provider"] = synth.converter.provider
        tick = clock()
        audio,rate = chinese_phrase("语音助手准备好了。")
        report.update(warm_synthesis_ms=round((clock()-tick)*1000),sample_rate=rate,peak=round(float(np.max(np.abs(audio))),3))
        check_audio = soxr.resample(audio,rate,16000)
        report["round_trip"] = rec.decode(check_audio).text
        report["round_trip_with_margins"] = rec.decode(np.pad(check_audio,(2800,3200))).text
        # A foreign-language reader can emit a perfectly loud "Chinese letter"
        # for every Han character. Require recognisable words from the test prompt.
        heard = report["round_trip"] + report["round_trip_with_margins"]
        report["chinese_words"] = [w for w in ("语音", "助手", "准备", "好了") if w in heard]
        if not report["chinese_words"]:
            raise RuntimeError("Could not recognise any Mandarin words from the test phrase")
        if args.cross:
            report["polyglot"]={}
            for code,msg in (("zh","今天天气很好。"), ("en","How can I help you today?"),
                             ("ja","明日は晴れますか？"),("ko","오늘은 날씨가 좋아요.")):
                signal,hz=synth.speak(msg,args.voice,lang=code)
                speech=rec.decode(soxr.resample(signal,hz,16000))
                if not len(signal) or not np.isfinite(signal).all() or np.max(np.abs(signal))<.005:
                    raise RuntimeError("Invalid multilingual output "+code)
                report["polyglot"][code] = [speech.language,speech.text,round(len(signal)/hz,2)]
                record()
        if args.languages:
            # Do not accumulate unrelated networks while checking native readers.
            if synth.converter:
                synth.converter.close()
                synth.converter = None
            synth.engines.clear()
            report["languages"] = {}
            for code, message in [("ja","音声の準備ができました。"), ("ko","안녕하세요. 반갑습니다."), ("yue","今晚我哋一齊去邊度食飯呀？")]:
                if code == "yue":
                    synth.engines.clear()
                pieces = speech_plan(for_speech(message), args.voice, hint=code)
                generated = []
                for part, key, lang in pieces:
                    arr, hz = synth.speak(part, key, lang=lang)
                    generated.append(soxr.resample(arr,hz,16000))
                detected = rec.decode(np.concatenate(generated))
                report["languages"][code] = [detected.language, detected.text]
                if detected.language != code or not detected.text:
                    raise RuntimeError("Language round trip failed: " + code)
        if args.audio:
            from .audio import probe_input
            mic, delay, sizes = probe_input()
            report.update(input_blocks=len(sizes),input_latency_ms=round(delay*1000),
                          input_host=mic.key.partition("|")[0])
            player = Player(silent_test=True)
            player.open()
            tick = clock()
            player.enqueue(audio,rate,first=True)
            player.wait(15)
            if player.first is None:
                raise RuntimeError("No DAC timestamp")
            report.update(playback_ms=round((player.first-tick)*1000),output_underruns=player.underruns,
                          output_host=player.current.key.partition("|")[0],system_mapper=player.mapped)
        record()
        if args.codex:
            from .codex import Codex
            client = Codex(ROOT)
            report["signed_in"]=client.signed_in()
            rows,_ = client.list(limit=5)
            report.update(codex=client.mode,session_list_count=len(rows))
            # Metadata only. Never resume or reserve an existing user chat in a test.
            report["occupied_skipped"] = sum(bool(row.get("busy")) for row in rows)
            report["attached_user_thread"] = bool(client.attached)
        report.update(cuda=synth.using_gpu, cpu_fallback=synth.force_cpu, ok=True,seconds=round(clock()-start,2))
        report.pop("checking",None)
    except BaseException:
        report["ok"] = False
        report["error"] = traceback.format_exc()[-3000:]
    finally:
        report["portaudio_imported"] = "sounddevice" in sys.modules
        if report["portaudio_imported"]:
            report.update(ok=False, error="Device-free checks must not initialize PortAudio.")
        record()
        if player:
            player.close()
        if client:
            client.close()
        if rec:
            rec.close()
        if synth and synth.converter:
            synth.converter.close()
        if window:
            window.close()
        if args.portable:
            faulthandler.disable()
            crashlog.close()
    return int(not report["ok"])
