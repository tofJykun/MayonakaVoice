from pathlib import Path
import os
import pytest
from dot import codex
from dot.ownership import writer_present
from dot.codex import Codex, CodexError, SessionBusy

A = "00000000-0000-0000-0000-000000000001"
B = "00000000-0000-0000-0000-000000000002"


class RPC:
    def __init__(self, *, conflict=False, state="notLoaded"):
        self.alive = True
        self.conflict = conflict
        self.state = state
        self.calls = []

    def call(self, method, params, **opts):
        self.calls.append(method)
        if method == "thread/resume" and self.conflict:
            raise CodexError("already has an active writer")
        if method in ("thread/resume", "thread/read"):
            return {"thread": {"id": params["threadId"], "status": {"type": self.state}},
                    "model": "keep", "serviceTier": "flex"}
        raise AssertionError(method)

    def close(self):
        self.alive = False


@pytest.mark.skipif(os.name!="nt", reason="Windows writer locking")
def test_read_only_probe_distinguishes_stale_and_locked(tmp_path):
    import msvcrt
    directory=tmp_path/"thread-writer-locks"
    assert not writer_present(A,tmp_path) and not directory.exists()
    directory.mkdir()
    path=directory/(A+".lock")
    with path.open("wb",buffering=0) as holder:
        assert not writer_present(A,tmp_path)
        msvcrt.locking(holder.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            assert writer_present(A,tmp_path) and not writer_present(B,tmp_path)
            assert not writer_present("../"+A,tmp_path)
        finally:
            msvcrt.locking(holder.fileno(),msvcrt.LK_UNLCK,1)
    assert not writer_present(A,tmp_path) and path.read_bytes()==b""


def test_busy_row_blocked_before_history_or_resume(tmp_path,monkeypatch):
    c=Codex(tmp_path)
    c.rpc=RPC()
    monkeypatch.setattr(codex,"writer_present",lambda thread: thread==A)
    assert c._row({"id":A})["busy"]
    assert c._row({"id":B,"status":{"type":"active"}})["busy"]
    assert not c._row({"id":B})["busy"]
    with pytest.raises(SessionBusy):
        c.select(A)
    with pytest.raises(CodexError):
        c.select("../apath")
    assert not c.rpc.calls and not c.selected
    c.rpc.state="active"
    with pytest.raises(SessionBusy):
        c.select(B)
    assert c.rpc.calls==["thread/read"]


def test_active_writer_race_leaves_original_client_alive(tmp_path,monkeypatch):
    monkeypatch.setattr(codex,"writer_present",lambda _:False)
    c=Codex(tmp_path)
    original=c.rpc=RPC()
    c.selected=c.attached=A
    candidate=RPC(conflict=True)
    monkeypatch.setattr(c,"_open_private",lambda:(candidate,""))
    with pytest.raises(SessionBusy):
        c.select(B)
    assert original.alive and c.rpc is original and not candidate.alive
    assert c.selected==c.attached==A and original.calls==["thread/read"]
    assert candidate.calls==["thread/resume"]
    candidate=RPC()
    c.select(B)
    assert not original.alive and c.attached==c.selected==B
    assert c.model=="keep" and c.tier=="flex" and candidate.alive
    c.select("")
    assert not candidate.alive and not c.selected and not c.attached


def test_private_stdio_even_when_desktop_is_running(tmp_path,monkeypatch):
    monkeypatch.setenv("CODEX_HOME",str(tmp_path))
    socket=tmp_path/"app-server-control"/"app-server-control.sock"
    socket.parent.mkdir()
    socket.touch()
    commands=[]
    class Local(RPC):
        def __init__(self, command, cwd):
            super().__init__()
            commands.append(command)
        def call(self, method, params, **opts):
            assert method=="initialize"
            return {}
        def write(self, msg):
            assert msg["method"]=="initialized"
    monkeypatch.setattr(codex,"Transport", Local)
    c=Codex(tmp_path,executable="codex.exe")
    c.connect()
    c.close()
    assert commands==[["codex.exe","app-server","--stdio"]]
