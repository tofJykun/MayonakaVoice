import pytest

from tools.check_delivery import compare_tiers


def rows(fast):
    return [dict(result="ok", runtime_id="r", voice="k", model="m", effort="low",
                 transport="stdio", endpoint_ms=288, backend="Virtual", mic=True,
                 question=f"问题{i}？", heard=f"问题{i}", spoken="回答。", fast_requested=fast,
                 fast_supported=True, codex=1600 if fast else 4200, local=750,
                 total_ms=2350 if fast else 4950, underruns=0, max_gap_ms=0.0)
            for i in range(5)]


def test_late_live_replies_remain_in_the_report():
    normal, fast = rows(False), rows(True)
    normal[0].update(codex=40500, total_ms=41250)
    values = compare_tiers(normal, fast, "r")
    assert values["normal_local"]["within"] == 5
    assert values["normal_total"]["within"] == 0
    assert values["normal_total"]["maximum_ms"] == 41250


@pytest.mark.parametrize("key,value", [
    ("effort", "high"), ("model", "other"), ("voice", "other"), ("heard", "unmatched"),
    ("fast_requested", True), ("result", "bad"), ("total_ms", 900), ("runtime_id", "old"),
    ("mic", False), ("backend", "physical"), ("question", "new"),
])
def test_tier_check_rejects_noncomparable_data(key, value):
    normal = rows(False)
    normal[2][key] = value
    with pytest.raises(ValueError):
        compare_tiers(normal, rows(True), "r")
