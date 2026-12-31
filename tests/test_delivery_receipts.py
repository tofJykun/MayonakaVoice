import pytest

from tools.check_delivery import first_run, responses


def normal():
    return dict(exe_sha256="exe", manifest_sha256="archive", cli_flags=[], exit_code=0,
                fast_default=False, adaptive_memory_default=False, phrase_flow_default=False,
                reserve_gpu_default=False, app_wait_seconds_default=0,
                system_font_default=True, silence_ms_default=0, wake_match_default="phonetic", proactive_default=True,
                fresh_profile=True, launch=True, setup=True, normal_exit=True,
                qt_from_app_runtime=True, no_extraction_directory=True, processes=1,
                saved_settings=True, empty_thread=True, app_ms=1100, setup_ms=1250, total_ms=16000,
                idle_cpu_system_percent=0.01, idle_private_mib=215, idle_rss_mib=241,
                idle_samples=[[3200, dict(count=1, private_mib=210)],
                              [14000, dict(count=1, private_mib=215)]])


def test_normal_launch_records_only_summary_fields():
    summary = first_run(normal(), "exe", "archive")
    assert summary["idle_private_mib"] == 215
    assert "idle_samples" not in summary


@pytest.mark.parametrize("override", [
    dict(exe_sha256="old"), dict(manifest_sha256="old"), dict(cli_flags=["--check"]),
    dict(fast_default=True), dict(empty_thread=False), dict(fresh_profile=False),
    dict(adaptive_memory_default=True), dict(phrase_flow_default=True), dict(reserve_gpu_default=True),
    dict(app_wait_seconds_default=False), dict(app_wait_seconds_default=60),
    dict(system_font_default=False), dict(silence_ms_default=672), dict(silence_ms_default=False),
    dict(wake_match_default="exact"), dict(proactive_default=False),
    dict(qt_from_app_runtime=False), dict(no_extraction_directory=False), dict(processes=2),
    dict(exit_code=1), dict(setup=False), dict(idle_samples=[]),
])
def test_reject_stale_or_incomplete_first_run(override):
    with pytest.raises(ValueError):
        first_run(normal() | override, "exe", "archive")


def test_cannot_compare_different_waveforms(monkeypatch):
    def replay(name):
        return dict(rows=[dict(case=i, voice="kokoro:3", heard="早", output_closed=True,
                               portaudio_imported=False, output_host="Virtual", timing={"mic": True},
                               input="早", answer="你好", local_ms=500, output_underruns=0,
                               max_queue_gap_ms=0, private_mib=500) for i in range(12)],
                    runtime_id="build", completed=True, casual=name.endswith("casual"),
                    endpoint_ms=288, input_sha256=name)

    monkeypatch.setattr("tools.check_delivery.load", replay)
    with pytest.raises(ValueError, match="same recordings"):
        responses("build")


@pytest.mark.parametrize("bad", ["gpu", "answer", "asr", "tts", ""])
def test_game_report_matches_the_control_by_case(monkeypatch, bad):
    def replay(name):
        if name == "casual-current":
            return [dict(runtime_id="build", result="ok", backend="Virtual", mic=True,
                         spoken="早", heard="问", question="问", total_ms=2000, codex=1100,
                         local=900, model="sample", fast_requested=True, fast_supported=True,
                         underruns=0, max_gap_ms=0)]*5
        game = name == "paced-game"
        rows = [dict(case=i, voice="kokoro:3", heard="早", output_closed=True,
                     portaudio_imported=False, output_host="Virtual", timing={"mic": True},
                     input="早", answer="你好", spoken="你好", local_ms=500+i*10+200*game,
                     output_underruns=0, max_queue_gap_ms=0, private_mib=550,
                     process_cpu_ms=100, gpu_enabled=not game) for i in range(12)]
        if game:
            rows.reverse()
            if bad == "gpu":
                rows[0]["gpu_enabled"] = True
            if bad == "answer":
                rows[1]["answer"] = "另一条"
        return dict(rows=rows, runtime_id="build", completed=True, casual=name.endswith("casual"),
                    endpoint_ms=288, input_sha256="same", reserve_gpu=game,
                    asr_threads=4 if bad=="asr" else 2, tts_threads=6 if bad=="tts" else 4)

    monkeypatch.setattr("tools.check_delivery.load", replay)
    if bad:
        with pytest.raises(ValueError, match="Game reader"):
            responses("build")
    else:
        result = responses("build")
        assert result["game"]["same_transcript"] == 12
        assert result["game"]["max_added_ms"] == 200
        assert result["game"]["cpu_seconds"] == 1.2
