"""Offline test with a new, empty Codex home. Never connects to or edits an existing chat."""
from __future__ import annotations
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dot.codex import Codex, SessionBusy, codex_exe
from dot.ownership import writer_present


def wait_for(sid, held):
    deadline = time.monotonic()+3.
    while writer_present(sid) != held:
        if time.monotonic() > deadline:
            raise AssertionError("Unexpected writer status")
        time.sleep(.02)


def fixture(c, title):
    c.prepare()
    sid = c.selected
    # Persist exactly one synthetic history item without a turn/start or a model request.
    c.rpc.call("thread/inject_items", {"threadId": sid, "items": [
        {"type": "message", "role": "user", "content": [{"type": "input_text", "text": title}]}]})
    c.rpc.call("thread/name/set", {"threadId": sid, "name": title})
    wait_for(sid, True)
    return sid


def main():
    exe = codex_exe()
    workspace = ROOT / ".work"
    workspace.mkdir(exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="ownership-", dir=workspace)).resolve()
    os.environ["CODEX_HOME"] = str(root)
    for name in ("OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_ORG_ID"):
        os.environ.pop(name, None)
    result = {"time": datetime.now(timezone.utc).isoformat(), "isolated": True,
              "turn_requests": 0, "production_chats_opened": 0, "ok": False}
    holder, other, viewer = (Codex(ROOT, executable=exe) for _ in range(3))
    try:
        a = fixture(holder, "Offline probe A")
        b = fixture(other, "Offline probe B")
        viewer.connect()
        assert viewer.mode == holder.mode == other.mode == "stdio"
        info = viewer.rpc.call("thread/read", {"threadId":a, "includeTurns":False})["thread"]
        assert viewer._row(info)["busy"] and not holder._row(info)["busy"]
        result["busy_metadata"] = True
        for c in (viewer, other):
            try:
                c.select(a)
            except SessionBusy:
                pass
            else:
                raise AssertionError("Opened a reserved test thread")
        assert other.attached == b and holder.attached == a and not viewer.attached
        assert other.rpc.call("thread/loaded/list", {"limit":5})["data"] == [b]
        assert not viewer.rpc.call("thread/loaded/list", {"limit":5})["data"]
        result["blocked_on_open"] = result["previous_preserved"] = True
        start = time.monotonic()
        holder.select("")
        wait_for(a, False)
        result["release_ms"] = round((time.monotonic()-start)*1000,1)
        assert not viewer._row(info)["busy"]
        viewer.select(a)
        wait_for(a, True)
        assert viewer.attached == a and viewer.selected == a
        assert not viewer._row(info)["busy"] and writer_present(b)
        result["released_then_resumed"] = True
        other.select("")
        wait_for(b,False)
        viewer.select(b)
        wait_for(a,False)
        wait_for(b,True)
        assert viewer.attached == b
        assert viewer.rpc.call("thread/loaded/list", {"limit":5})["data"] == [b]
        result["previous_released_on_switch"] = True
        holder.select(a)
        wait_for(a,True)
        assert writer_present(b)
        result["parallel_independent_chats"] = True
    finally:
        for c in (holder, other, viewer):
            c.close()
    wait_for(a,False)
    wait_for(b,False)
    result["released_on_close"] = result["ok"] = True
    dest = ROOT/"reports/session-ownership.json"
    dest.parent.mkdir(exist_ok=True)
    dest.write_text(json.dumps(result,indent=2),encoding="utf-8")
    print(result)


if __name__ == "__main__":
    main()
