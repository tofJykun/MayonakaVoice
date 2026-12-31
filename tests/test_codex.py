from collections import deque
import pytest
from dot.codex import Codex, CodexError, session_label


class RPC:
    def __init__(self, packets):
        self.pending = deque((i, m) for i,m in enumerate(packets))
        self.writes = []
        self.alive = True

    def write(self, msg):
        self.writes.append(msg)

    def send(self, method, params):
        self.writes.append((method,params))

    def next(self, timeout):
        raise AssertionError("Unexpected read beyond fixture")

    def close(self):
        self.alive = False


def item(phase, body="Body", thread="A", turn="B", key="X", stage="completed"):
    return {"method":"item/"+stage, "params":{"threadId":thread,"turnId":turn,
            "item":{"type":"agentMessage","id":key,"phase":phase,"text":body}}}


def done(status="completed"):
    return {"method":"turn/completed","params":{"threadId":"A","turn":{"id":"B","status":status}}}


def delta(txt="final", thread="A", turn="B"):
    return {"method":"item/agentMessage/delta","params":{"itemId":"X","threadId":thread,"turnId":turn,"delta":txt}}


def fixture(packets,tmp_path):
    events = []
    c = Codex(tmp_path,lambda k,v:events.append((k,v)))
    c.selected = "A"
    c.active = "B"
    c.rpc = RPC(packets)
    return c, events


def test_final_only_and_session_isolation(tmp_path):
    c,events = fixture([item("commentary","progress",key="Y"),item("final_answer","other chat",thread="C"),
                      item("final_answer","other turn",turn="3"),item("final_answer","",stage="started"),
                      delta("wrong","z"),delta("yes"),item("final_answer","yes"),done()],tmp_path)
    assert c._stream(None) == "yes"
    assert [v[0] for k,v in events if k in ("delta","answer")] == ["yes","yes"]
    assert [v for k,v in events if k=="progress"] == ["progress"]


def test_legacy_and_interrupt(tmp_path):
    c,events = fixture([item(None,"first"),item(None,"last"),done()],tmp_path)
    assert c._stream(None)=="last"
    assert len(events)==1
    c,events = fixture([done("interrupted")],tmp_path)
    c.cancel()
    assert c._stream(None)==""
    assert c.rpc.writes==[("turn/interrupt",{"threadId":"A","turnId":"B"})]
    c,events=fixture([done("failed")],tmp_path)
    with pytest.raises(CodexError):
        c._stream(None)


def test_no_blanket_approvals(tmp_path):
    approval={"method":"item/commandExecution/requestApproval","params":{"threadId":"A","turnId":"B"},"id":2}
    unrelated={"method":approval["method"],"params":{"threadId":"A","turnId":"D"},"id":3}
    c,_=fixture([unrelated,approval,done()],tmp_path)
    c._stream(None)
    assert c.rpc.writes==[{"id":2,"result":{"decision":"decline"}}]


def test_title_whitespace():
    assert session_label({"id":"one","name":None,"preview":" a\n  b \n"})=="a b"


def test_cancel_before_and_during_prepare(tmp_path):
    import threading
    cancelled=threading.Event()
    c=Codex(tmp_path)
    cancelled.set()
    c.prepare=lambda:pytest.fail("Unexpected connection")
    assert c.turn("cancel",cancelled=cancelled)==""
    cancelled.clear()
    c.prepare=cancelled.set
    assert c.turn("cancel",cancelled=cancelled)==""


def test_busy_selected_chat_is_not_steered(tmp_path):
    c=Codex(tmp_path)
    c.selected=c.attached="A"
    c.rpc=RPC([])
    calls=[]
    def call(method, params):
        calls.append(method)
        return {"thread":{"id":"A","status":{"type":"active"}}}
    c.rpc.call=call
    with pytest.raises(CodexError,match="busy"):
        c.turn("Should not send")
    assert calls==["thread/read"] and not c.rpc.writes


def test_chat_prompt_and_fast_do_not_replace_the_model_or_stick(tmp_path):
    from dot.codex import CASUAL
    c = Codex(tmp_path)
    c.rpc = RPC([])
    c.selected = c.attached = "S"
    c.model = "chosen"
    c._fast_models = {"chosen"}
    c.prepare = lambda: None
    c._stream = lambda _: "ok"
    turns = []
    def call(method, params, **opts):
        assert method == "turn/start"
        turns.append(params)
        return {"turn": {"id": "B"}}
    c.rpc.call = call
    c.turn("hello", casual=True, fast_tier=True)
    c.turn("run tests")
    assert turns[0]["input"][0]["text"] == "hello"
    assert turns[0]["input"] == [{"type":"text", "text":"hello", "text_elements":[]}]
    assert turns[0]["serviceTierForTurn"] == "priority"
    assert not ({"effort", "model", "serviceTier"} & set(turns[0]))
    assert turns[1] == {"threadId":"S", "input":[{"type":"text", "text":"run tests", "text_elements":[]}]}
    c.model = "other"
    c.turn("hi", fast_tier=True)
    assert "serviceTierForTurn" not in turns[-1]
    c.turn("你叫什么名字？")
    assert turns[-1]["input"][0]["text"] == "你叫什么名字？"
    assert all(name in turns[-1]["input"][1]["text"] and name in CASUAL for name in ("晓夜", "Mayonaka"))
    c.turn("请修改项目名字。")
    assert len(turns[-1]["input"]) == 1
    from dot.codex import STYLE, VOICE_NOTES
    original = "这句话值得想一想。"
    count = len(turns)
    c.turn(original, casual=True, style=True)
    assert len(turns) == count + 1
    assert turns[-1]["input"][0]["text"] == original
    assert len(turns[-1]["input"]) == 1
    assert "[[" not in CASUAL and "GUIDE" not in CASUAL and CASUAL + STYLE in VOICE_NOTES
    c.turn(original, casual=False, style=True)
    assert turns[-1]["input"] == [{"type":"text","text":original,"text_elements":[]}]


def test_guide_stays_on_the_attached_thread_even_during_prepare(tmp_path):
    c = Codex(tmp_path)
    c.rpc = RPC([])
    c.selected = c.attached = "inbox"
    calls = []
    c.rpc.call = lambda method, params, **kw: calls.append((method, params)) or {"turn":{"id":"silent"}}
    c._stream = lambda _: "ok"
    c.prepare = lambda: None
    for sid in ("", "research"):
        with pytest.raises(CodexError, match="Session changed"):
            c.turn("guide", required_thread=sid)
    assert calls == []
    c.turn("guide", required_thread="inbox")
    assert calls == [("turn/start", {"threadId":"inbox", "input":[
        {"type":"text", "text":"guide", "text_elements":[]}]})]
    c.prepare = lambda: setattr(c, "selected", "research")
    with pytest.raises(CodexError, match="Session changed"):
        c.turn("guide", required_thread="inbox")
    assert len(calls) == 1


def test_casual_model_selection_only_applies_to_a_new_thread(tmp_path):
    client = Codex(tmp_path, ephemeral=True)
    client.rpc = RPC([])
    calls = []

    def call(method, params, **kwargs):
        calls.append((method, params.copy()))
        if method == "model/list":
            row = {"model": "quick", "additionalSpeedTiers": ["fast"],
                   "supportedReasoningEfforts": [{"reasoningEffort": "low"}]}
            return {"data": [row, dict(row, model="hidden", hidden=True),
                             dict(row, model="slow", supportedReasoningEfforts=[])]}
        if method in ("thread/start", "thread/resume"):
            return {"thread": {"id": params.get("threadId", "A")}, "model": params.get("model", "default")}
        assert method == "turn/start"
        return {"turn": {"id": "B"}}

    client.rpc.call = call
    client._stream = lambda handler: "done"
    assert client.model_choices() == ("quick",)
    client.casual_model = "quick"
    client.turn("test", casual=True, fast_tier=True)
    assert calls[1][1]["model"] == "quick"
    assert calls[1][1]["config"] == {"model_reasoning_effort": "low"}
    assert calls[2][1]["serviceTierForTurn"] == "priority"
    client.selected, client.attached = "existing", ""
    client.turn("test", casual=True)
    assert calls[-2] == ("thread/resume", {"threadId": "existing", "excludeTurns": True})
    assert not ({"model", "config", "serviceTierForTurn"} & calls[-1][1].keys())
    client.selected = client.attached = ""
    client.turn("work task")
    assert not ({"model", "config"} & calls[-2][1].keys())
    assert [k for k, _ in calls].count("model/list") == 1
    client.selected = client.attached = ""
    client.casual_model = "removed"
    count = len(calls)
    with pytest.raises(CodexError, match="unavailable"):
        client.turn("no silent substitution", casual=True)
    assert len(calls) == count
