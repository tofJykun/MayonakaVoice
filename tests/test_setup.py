from pathlib import Path
import os
import threading
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
import pytest

from dot.codex import Codex, CodexError
from dot import dependencies as deps
from dot import paths
from dot.setup_ui import SetupDialog
from main import make_app


class Auth:
    alive = True

    def __init__(self, host="chatgpt.com"):
        self.host = host
        self.calls = []
        self.events = [{"method":"account/login/completed","params":{"success":True,"loginId":"other"}},
                       {"method":"account/login/completed","params":{"success":True,"loginId":"only-this"}}]

    def call(self, method, params, **kw):
        self.calls.append((method, params))
        if method == "account/read":
            return {"account": {"type":"chatgpt"} if not self.events else None, "requiresOpenaiAuth":True}
        if method == "account/login/start":
            return {"type":"chatgpt","loginId":"only-this","authUrl":"https://"+self.host+"/login"}
        if method == "account/login/cancel":
            return {}
        raise AssertionError(method)

    def next(self, timeout):
        return 0., self.events.pop(0)


def test_official_login_matches_only_this_flow(tmp_path):
    client = Codex(tmp_path)
    client.rpc = Auth()
    assert not client.signed_in()
    urls = []
    assert client.login(urls.append, threading.Event())
    assert urls == ["https://chatgpt.com/login"]
    assert not client.rpc.events
    assert all(params.get("refreshToken") is not True for _,params in client.rpc.calls)


@pytest.mark.parametrize("host",["chatgpt.com.example.invalid", "127.0.0.1", "user@auth.openai.com", "auth.openai.com:4430"])
def test_no_unexpected_login_sites(tmp_path, host):
    client = Codex(tmp_path)
    client.rpc = Auth(host)
    urls = []
    with pytest.raises(CodexError):
        client.login(urls.append, threading.Event())
    assert not urls and client.rpc.calls[-1][0] == "account/login/cancel"


def test_cancel_login_flow(tmp_path):
    client = Codex(tmp_path)
    client.rpc = Auth()
    stop = threading.Event()
    stop.set()
    assert not client.login(lambda url: pytest.fail("cancelled"), stop)
    assert client.rpc.calls[-1] == ("account/login/cancel", {"loginId":"only-this"})


def test_missing_deps_and_manual_paths(tmp_path, monkeypatch):
    app = make_app()
    missing = deps.inspect(tmp_path, tmp_path)
    assert missing["asr"] and missing["tts"]
    monkeypatch.delenv("MAYONAKA_CODEX", raising=False)
    fake = tmp_path/"codex.exe"
    fake.touch()
    d = SetupDialog(None)
    d.fields["codex"].setText(str(fake))
    d.fields["workspace"].setText(str(tmp_path))
    d.fields["asr"].setText(str(tmp_path))
    assert not d.check()
    d.fields["asr"].setText(str(paths.ASR_HOME))
    assert d.check()
    d.close()
    app.processEvents()


def test_release_validation_ignores_voice_choices_but_checks_hash(tmp_path):
    path = tmp_path/"portable.json"
    path.write_text('{"files":{"Runtime/z":{"bytes":1,"sha256":"bad"},"Voices/a.voma":{"bytes":1}}}')
    assert deps.validate_release(tmp_path) == ["Runtime/z"]
    (tmp_path/"Runtime").mkdir()
    (tmp_path/"Runtime/z").write_bytes(b"v")
    assert deps.validate_release(tmp_path) == []
    assert deps.validate_release(tmp_path, hashes=True) == ["Runtime/z"]
