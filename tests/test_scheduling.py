"""The synthesis preference must be optional and respect existing policies."""
import struct

import pytest

from dot import runtime
from dot.scheduling import _select


def topology(*, count=6, split=True, shuffled=False, flags=0, group=0, node=0):
    rows = []
    for i in range(20):
        rank = int(split and i < 2 * count)
        core = i - i % 2 if rank else i
        rows.append(struct.pack("<IIII", 32, 0, 4000 + i,
                                group | (i << 16) | (core << 24))
                    + bytes([0, node, rank, flags if i == 2 else 0]) + bytes(12))
    if shuffled:
        rows.reverse()
    return b"".join(rows)


MASK = 2**20 - 1


def test_preference_uses_os_ids_not_indices_or_smt_siblings():
    expected = tuple(range(4000, 4012, 2))
    assert _select(topology(), MASK) == expected
    assert _select(topology(shuffled=True, flags=1), MASK) == expected
    assert _select(struct.pack("<II", 8, 3) + topology(), MASK) == expected


@pytest.mark.parametrize("kw", [dict(split=False), dict(group=1), dict(count=5), dict(node=1),
                                dict(flags=2), dict(flags=4), dict(flags=8)])
def test_no_preference_on_reserved_small_uniform_or_unfamiliar_machines(kw):
    assert not _select(topology(**kw), MASK)


def test_partial_or_restricted_information_changes_nothing():
    raw = topology()
    for data in (b"", raw[:-1], bytes(8), raw + b"x", raw[:32] + raw[:32] + raw[64:]):
        assert not _select(data, MASK)
    assert not _select(raw, MASK - 2)
    assert not _select(raw, MASK | (1 << 20))


def test_converter_size_and_scheduler_opt_out(monkeypatch):
    from dot import scheduling
    count = []
    monkeypatch.setattr(runtime.sys, "platform", "win32")
    monkeypatch.setenv("DOT_CPU", "1")
    monkeypatch.delenv("MAYONAKA_SYSTEM_SCHEDULER", raising=False)
    monkeypatch.setattr(scheduling, "prefer_fast_cores",
                        lambda *, limited: count.append(limited) or (4 if limited else 6))
    monkeypatch.setattr(runtime, "_reserve_gpu", False)
    monkeypatch.setattr(runtime, "_fast_cores", 0)
    monkeypatch.setattr(runtime, "_active", None)
    assert not runtime.setup() and not runtime.setup()
    assert count == [False] and runtime.conversion_threads(False) == 6
    assert runtime.conversion_threads(True) == 4
    for reserve in (True, False):
        monkeypatch.setattr(runtime, "_active", None)
        monkeypatch.setattr(runtime, "_fast_cores", 0)
        monkeypatch.setattr(runtime, "_reserve_gpu", reserve)
        if not reserve:
            monkeypatch.setenv("MAYONAKA_SYSTEM_SCHEDULER", "1")
        assert not runtime.setup()
        assert count == [False, True] and runtime.conversion_threads(False) == 4


@pytest.mark.parametrize("cores,regular,game", [
    (1, 1, 1), (4, 2, 2), (8, 2, 2), (12, 4, 4), (16, 5, 4), (20, 6, 4), (64, 6, 4),
])
def test_game_reader_never_expands_the_worker_pool(monkeypatch, cores, regular, game):
    monkeypatch.setattr(runtime.os, "cpu_count", lambda: cores)
    monkeypatch.setattr(runtime, "_reserve_gpu", False)
    assert runtime.tts_threads(False) == regular
    assert runtime.tts_threads(True) == min(cores, 4)
    monkeypatch.setattr(runtime, "_reserve_gpu", True)
    assert runtime.tts_threads(False) == game
