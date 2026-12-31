from types import SimpleNamespace

import pytest

from tools import webengine_preflight as checks


def test_blocked_pipe_exits_cleanly_before_renderer(monkeypatch, capsys):
    def denied():
        raise PermissionError(13, "access denied")

    monkeypatch.setattr(checks, "sys", SimpleNamespace(platform="win32", stderr=checks.sys.stderr))
    monkeypatch.setattr(checks, "check_pipe", denied)
    with pytest.raises(SystemExit) as result:
        checks.require_renderer()
    assert result.value.code == 3
    assert "access denied" in capsys.readouterr().err


def test_windows_probe_is_only_used_for_windows(monkeypatch):
    calls = []
    monkeypatch.setattr(checks, "check_pipe", lambda: calls.append("probe"))
    monkeypatch.setattr(checks, "sys", SimpleNamespace(platform="linux"))
    checks.require_renderer()
    assert calls == []
    checks.sys.platform = "win32"
    checks.require_renderer()
    assert calls == ["probe"]


@pytest.mark.parametrize("reply", [b"mv", b"", None])
def test_probe_closes_both_handles_even_on_bad_read(monkeypatch, reply):
    import multiprocessing
    actions = []
    reader = SimpleNamespace(close=lambda: actions.append("r"), poll=lambda delay: reply is not None,
                             recv_bytes=lambda limit: reply)
    writer = SimpleNamespace(close=lambda: actions.append("w"), send_bytes=actions.append)
    monkeypatch.setattr(multiprocessing, "Pipe", lambda duplex: (reader, writer))
    if reply == b"mv":
        checks.check_pipe()
    else:
        with pytest.raises(OSError):
            checks.check_pipe()
    assert actions == [b"mv", "w", "r"]
