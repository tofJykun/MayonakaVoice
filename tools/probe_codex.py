"""Exercise Codex on a new disposable thread, never sending to any pre-existing chat."""
from pathlib import Path
import json
import sys
import threading
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dot.codex import Codex


def run(live=False, standalone=False):
    start = monotonic()
    summary = {}
    def events(name, payload):
        if name == "connected":
            print("connected", payload["mode"], flush=True)
        elif name == "attached":
            print("attached", "ok", flush=True)
        elif name in ("answer", "delta"):
            print(name, round(payload[1]-start, 2), str(payload[0])[:70], flush=True)

    c = Codex(ROOT, events)
    created = None
    timer = threading.Timer(120, c.cancel)
    timer.daemon = True
    timer.start()
    try:
        c.connect()
        assert c.mode=="stdio"
        sessions, _ = c.list(limit=12)
        summary.update(transport=c.mode, page_size=len(sessions))
        print("Session count in first page", len(sessions), flush=True)
        summary["busy_count"] = sum(t["busy"] for t in sessions)
        assert not c.attached
        if live:
            c.prepare(ephemeral=standalone)
            if not standalone:
                created = c.selected
            first = c.selected
            result = c.turn("仅回复四个汉字「语音就绪」，不要使用工具。")
            print("First turn", result[:100], flush=True)
            assert "语音就绪" in result
            summary["first_reply"] = result
            second = Codex(ROOT, events)
            try:
                if not standalone:
                    from dot.codex import SessionBusy
                    try:
                        second.select(first)
                    except SessionBusy:
                        summary["blocked_while_owned"] = True
                    else:
                        raise AssertionError("A second writer was allowed")
                    c.select("")
                    second.select(first)
                    summary["history_entries"] = len(second.history())
                    use = second
                else:
                    use = c
                result = use.turn("请原样复述上一条回复，仅四个汉字，不要使用工具。")
                print("Second turn", result[:100], "same session", first==use.selected, flush=True)
                assert first==use.selected and "语音就绪" in result
                summary.update(second_reply=result, same_thread=first==use.selected,
                               independent_connection=use is second)
            finally:
                if created and second.attached == created and second.rpc and second.rpc.alive:
                    second.rpc.call("thread/archive", {"threadId": created})
                    summary["test_thread_archived"] = True
                second.close()
    finally:
        timer.cancel()
        if created and created == c.selected and c.rpc and c.rpc.alive:
            c.rpc.call("thread/archive", {"threadId": created})
            summary["test_thread_archived"] = True
            print("Archived only the new test thread", flush=True)
        c.close()
    summary["elapsed_s"] = round(monotonic()-start,2)
    if live:
        (ROOT/"reports").mkdir(exist_ok=True)
        file = ROOT/"reports"/("codex-"+c.mode+".json")
        file.write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")


if __name__ == "__main__":
    run("--live" in sys.argv,"--stdio" in sys.argv)
