"""Minimal, session-specific client for the local Codex App Server JSONL protocol."""
from __future__ import annotations

from collections import deque
import json
import os
from pathlib import Path
from queue import Queue, Empty
from .paths import find_codex, TTS_HOME
import subprocess
import threading
from time import perf_counter as monotonic
from typing import Callable
from .ownership import ID_PATTERN, writer_present
from .identity import IDENTITY, about_name

LEGACY_CASUAL = ("[MayonakaVoice · this turn only] Answer immediately in the speaker's language. For a simple question "
          "say just the answer, usually 2-12 Chinese characters or a few words. No restatement, intro or emoji. "
          "Use conversational punctuation. Skip tools for small talk. Still carry out real tasks in full.")
# Read-only compatibility with old histories. Never append format examples to a turn.
STYLE = (" When helpful you may start with one silent cue such as [[tone=warm]], [[tone=bright]], "
         "[[tone=serious]] or [[tone=calm]]. Omit it for neutral speech.")
PREVIOUS_CASUAL = ("[MayonakaVoice · this turn only] Reply immediately in the speaker's language. Give the answer first in "
                   "one short natural sentence, ideally under 25 Chinese characters or 15 words. No routine preamble. "
                   "For simple chat, skip tools. For a real task, still do the work. Use expressive punctuation.")
CASUAL = LEGACY_CASUAL + " " + IDENTITY
NAME_NOTE = "[MayonakaVoice · this turn only] " + IDENTITY
VOICE_NOTES = (CASUAL + STYLE, CASUAL, LEGACY_CASUAL + STYLE, LEGACY_CASUAL,
               PREVIOUS_CASUAL + STYLE, PREVIOUS_CASUAL, NAME_NOTE)


class CodexError(Exception):
    pass


class SessionBusy(CodexError):
    def __init__(self, thread_id):
        self.thread_id = thread_id
        super().__init__("该会话由其他客户端占用，请在原客户端释放后刷新。"
                         " / This Codex session is busy. Release it in the other client and refresh.")


def codex_exe() -> str:
    path = find_codex()
    if path is None:
        raise CodexError("Choose codex.exe in Setup or install Codex CLI.")
    return str(path)


def safe_env():
    env = os.environ.copy()
    # Do not make a CLI subprocess impersonate a parent turn, or pass GPU paths to Codex tools.
    for key in ("CODEX_SESSION_ID", "CODEX_THREAD_ID", "CODEX_TOOL_CALL_ID"):
        env.pop(key, None)
    gpu = str(TTS_HOME / "cuda").casefold()
    env["PATH"] = os.pathsep.join(x for x in env.get("PATH", "").split(os.pathsep)
                                  if not x.casefold().startswith(gpu))
    return env


def session_label(thread):
    title = thread.get("name") or thread.get("preview") or thread["id"]
    return " ".join(title.split())[:70]


class Transport:
    """One local client. Closing it never stops the shared Codex daemon."""
    def __init__(self, command, cwd):
        self.events = Queue()
        self.pending = deque()
        self._id = 0
        self._write_lock = threading.Lock()
        self._stderr = deque(maxlen=4)
        self._process = subprocess.Popen(
            command, cwd=str(cwd), env=safe_env(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        threading.Thread(target=self._read, daemon=True, name="dot-codex-events").start()
        threading.Thread(target=self._drain, daemon=True, name="dot-codex-stderr").start()

    def _read(self):
        try:
            for line in self._process.stdout:
                try:
                    msg = json.loads(line)
                except (ValueError, UnicodeError):
                    continue
                if isinstance(msg, dict):
                    self.events.put((monotonic(), msg))
        finally:
            self.events.put((monotonic(), None))

    def _drain(self):
        for line in self._process.stderr:
            self._stderr.append(line.decode("utf8", "replace").strip()[:300])

    @property
    def alive(self):
        return self._process.poll() is None

    def write(self, message):
        raw = json.dumps(message, ensure_ascii=False, separators=(",", ":"))
        with self._write_lock:
            if not self.alive:
                raise CodexError("Codex disconnected")
            try:
                payload = (raw + "\n").encode("utf8")
                self._process.stdin.write(payload)
                self._process.stdin.flush()
            except Exception as exc:
                raise CodexError("Codex disconnected") from exc

    def send(self, method, params):
        self._id += 1
        self.write({"id": self._id, "method": method, "params": params})
        return self._id

    def next(self, timeout=None):
        try:
            stamp, msg = self.events.get(timeout=timeout)
        except Empty:
            raise TimeoutError("Codex did not respond in time") from None
        if msg is None:
            raise CodexError("Codex disconnected" + (" · " + self._stderr[-1] if self._stderr else ""))
        return stamp, msg

    def call(self, method, params, timeout=25, *, preserve=False):
        rid = self.send(method, params)
        deadline = monotonic() + timeout
        while True:
            stamp, msg = self.next(max(0., deadline - monotonic()))
            if not msg.get("method") and msg.get("id") == rid:
                if "error" in msg:
                    raise CodexError(msg["error"].get("message", str(msg["error"])))
                return msg.get("result", {})
            if preserve or ("method" in msg and "id" in msg):
                self.pending.append((stamp, msg))

    def close(self):
        try:
            self._process.stdin.close()
            self._process.wait(timeout=.7)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            if self.alive:
                self._process.terminate()
                try:
                    self._process.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    self._process.kill()


class Codex:
    """Serial control plane. Only responses for the chosen thread AND issued turn reach the voice."""
    def __init__(self, cwd, event: Callable = lambda *args: None, *, ephemeral=False, executable=None):
        self.cwd = Path(cwd).resolve()
        self.event = event
        self.rpc = None
        self.mode = ""
        self.selected = ""
        self.attached = ""
        self.active = ""
        self._abort = threading.Event()
        self.ephemeral = ephemeral
        self.executable = executable
        self.model = ""
        self.reasoning = None
        self.tier = None
        self._new_casual = False
        self._fast_models = None
        self._models = None
        self.casual_model = ""

    def _open_private(self):
        # A private app-server has one lifetime and at most one resumed chat.
        # Sharing a desktop proxy can reuse the desktop's own writer, which
        # defeats isolation even if the other client is only displaying a chat.
        exe = str(self.executable) if self.executable else codex_exe()
        rpc = Transport([exe, "app-server", "--stdio"], self.cwd)
        try:
            response = rpc.call("initialize", {
                "clientInfo": {"name": "mayonaka_voice", "title": "MayonakaVoice", "version": "1.0.0"},
                "capabilities": {"experimentalApi": False}
            }, timeout=18)
            rpc.write({"method": "initialized", "params": {}})
            return rpc, response.get("userAgent", "")
        except Exception:
            rpc.close()
            raise

    def connect(self):
        if self.rpc and self.rpc.alive:
            return
        self.close()
        self.rpc, version = self._open_private()
        self.mode = "stdio"
        self.event("connected", {"mode": self.mode, "version": version})

    def signed_in(self):
        """Use the supported status RPC. No account fields or token files enter app preferences."""
        self.connect()
        state = self.rpc.call("account/read", {"refreshToken": False}, timeout=12)
        return state.get("account") is not None or state.get("requiresOpenaiAuth") is False

    def login(self, open_url, cancelled, *, timeout=300):
        from urllib.parse import urlsplit
        self.connect()
        flow = self.rpc.call("account/login/start", {"type": "chatgpt"}, timeout=25)
        login_id = flow.get("loginId")
        completed = False
        try:
            link = flow.get("authUrl") or ""
            parsed = urlsplit(link)
            if (flow.get("type") != "chatgpt" or not login_id or parsed.scheme != "https"
                    or parsed.hostname not in ("auth.openai.com", "chatgpt.com", "auth0.openai.com")
                    or parsed.port not in (443, None) or parsed.username or parsed.password):
                raise CodexError("Unexpected sign-in response from Codex.")
            if cancelled.is_set():
                return False
            if open_url(link) is False:
                raise CodexError("Could not open your browser.")
            deadline = monotonic() + timeout
            while monotonic() < deadline and not cancelled.is_set():
                try:
                    _, msg = self.rpc.next(.4)
                except TimeoutError:
                    continue
                params = msg.get("params") or {}
                if msg.get("method") == "account/login/completed" and params.get("loginId") == login_id:
                    completed = True
                    if not params.get("success"):
                        raise CodexError("Codex sign-in was not completed. Please try again.")
                    return self.signed_in()
            if not cancelled.is_set():
                raise TimeoutError("Codex sign-in timed out.")
            return False
        finally:
            if login_id and not completed and self.rpc and self.rpc.alive:
                try:
                    self.rpc.call("account/login/cancel", {"loginId": login_id}, timeout=3)
                except (OSError, CodexError, TimeoutError):
                    pass

    def list(self, query="", cursor=None, limit=50):
        self.connect()
        params = {"limit": limit, "sortKey": "updated_at", "archived": False,
                  "sourceKinds": ["cli", "vscode", "exec", "appServer"],
                  "currentAccountOnly": True, "useStateDbOnly": True}
        if query:
            params["searchTerm"] = query
        if cursor:
            params["cursor"] = cursor
        data = self.rpc.call("thread/list", params)
        return [self._row(t) for t in data["data"]], data.get("nextCursor")

    def _row(self, thread):
        state = (thread.get("status") or {}).get("type", "")
        sid = thread["id"]
        busy = sid != self.attached and (state == "active" or writer_present(sid))
        return {"id": sid, "title": session_label(thread), "cwd": thread.get("cwd", ""),
                "updated": thread.get("updatedAt", 0), "state": state, "busy": busy}

    @staticmethod
    def _resume(rpc, thread_id):
        if writer_present(thread_id):
            raise SessionBusy(thread_id)
        try:
            data = rpc.call("thread/resume", {"threadId": thread_id, "excludeTurns": True}, timeout=45)
        except CodexError as exc:
            if ("active writer" in str(exc).casefold() or "thread-store conflict" in str(exc).casefold()
                    or writer_present(thread_id)):
                raise SessionBusy(thread_id) from exc
            raise
        if data["thread"]["id"] != thread_id:
            raise CodexError("Codex returned another session")
        if (data["thread"].get("status") or {}).get("type") == "active":
            raise SessionBusy(thread_id)
        return data

    def select(self, thread_id: str):
        if self.active:
            raise CodexError("A turn is still active")
        if not thread_id:
            if self.attached:
                self.close()
            self.selected = ""
            self.model, self.reasoning, self.tier = "", None, None
            return None
        if not ID_PATTERN.fullmatch(thread_id):
            raise CodexError("无效的会话 ID / Invalid session ID")
        thread_id = thread_id.lower()
        self.connect()
        owned = self.attached == thread_id
        if not owned and writer_present(thread_id):
            raise SessionBusy(thread_id)
        thread = self.rpc.call("thread/read", {"threadId": thread_id, "includeTurns": False})["thread"]
        if thread["id"] != thread_id:
            raise CodexError("Session ID mismatch")
        if (thread.get("status") or {}).get("type") == "active":
            raise SessionBusy(thread_id)
        if owned:
            return thread

        # Preserve the current chat if a second client wins the race between
        # our read-only probe and Codex's authoritative exclusive resume.
        previous = self.rpc
        candidate = self._open_private()[0] if self.attached else previous
        try:
            data = self._resume(candidate, thread_id)
        except Exception:
            # Never leave a timed-out, possibly attached writer in the background.
            if candidate is previous:
                self.close()
            else:
                candidate.close()
            raise
        self.rpc = candidate
        self.selected = self.attached = thread_id
        self.model = data.get("model", "")
        self.reasoning = data.get("reasoningEffort")
        self.tier = data.get("serviceTier")
        if previous is not candidate:
            previous.close()
        return thread

    def history(self, limit=8):
        if not self.selected:
            return []
        result = self.rpc.call("thread/turns/list", {"threadId": self.selected, "limit": limit,
                                                  "itemsView": "full", "sortDirection": "desc"})
        messages = []
        for turn in reversed(result["data"]):
            for item in turn.get("items", []):
                if item.get("type") == "userMessage":
                    body = " ".join(c.get("text", "") for c in item.get("content", [])
                                    if c.get("type") == "text" and c.get("text") not in VOICE_NOTES)
                    for suffix in VOICE_NOTES:
                        if body.endswith(suffix):
                            body = body[:-len(suffix)].rstrip()
                    if body.strip() and not body.startswith("# AGENTS.md instructions"):
                        messages.append(("user", body[:6000]))
                elif item.get("type") == "agentMessage" and item.get("phase") in (None, "final_answer"):
                    if item.get("text"):
                        messages.append(("agent", item["text"][:12000]))
        return messages[-limit * 2:]

    def prepare(self, ephemeral=None):
        self.connect()
        if self.attached and self.attached == self.selected:
            if not self.ephemeral:
                status = self.rpc.call("thread/read", {"threadId": self.selected, "includeTurns": False})
                if status["thread"].get("status", {}).get("type") == "active":
                    raise CodexError("This Codex session is busy. Wait until its current turn finishes.")
            return
        if self.selected:
            try:
                data = self._resume(self.rpc, self.selected)
            except Exception:
                self.close()
                raise
        else:
            if ephemeral is not None:
                self.ephemeral = ephemeral
            ephemeral = self.ephemeral
            params = {"cwd": str(self.cwd), "ephemeral": ephemeral, "sandbox": "read-only",
                      "approvalPolicy": "on-request",
                      "developerInstructions": "The user is using MayonakaVoice. Respond in their language. " + IDENTITY}
            if self._new_casual:
                if self.casual_model:
                    if self.casual_model not in self.model_choices():
                        raise CodexError("所选日常对话模型当前不可用，请在对话设置中重新选择。 / "
                                         "The selected model is unavailable. Choose one in Chat settings.")
                    params["model"] = self.casual_model
                params["config"] = {"model_reasoning_effort": "low"}
            data = self.rpc.call("thread/start", params, timeout=45)
            self.selected = data["thread"]["id"]
        self.model = data.get("model", "")
        self.reasoning = data.get("reasoningEffort")
        self.tier = data.get("serviceTier")
        self.attached = self.selected
        if data["thread"].get("status", {}).get("type") == "active":
            self.close()
            raise SessionBusy(self.selected)
        self.event("attached", {"id": self.selected, "title": session_label(data["thread"]),
                                "model": self.model, "effort": self.reasoning, "tier": self.tier})

    def model_choices(self):
        """Discover visible models suitable for a new low-effort chat. No turn is sent."""
        if self._models is None:
            try:
                rows = self.rpc.call("model/list", {"limit": 100, "includeHidden": True}, timeout=6)["data"]
                available = []
                for row in rows:
                    name = row.get("model") or row.get("id")
                    levels = row.get("supportedReasoningEfforts") or []
                    if (not row.get("hidden") and isinstance(name, str) and name and name not in available
                            and any(v.get("reasoningEffort") == "low" for v in levels)):
                        available.append(name)
                self._fast_models = {identifier for row in rows
                    if "fast" in (row.get("additionalSpeedTiers") or [])
                    or any(t.get("id") == "priority" for t in (row.get("serviceTiers") or []))
                    for identifier in (row.get("id"), row.get("model")) if identifier}
                self._models = tuple(available)
            except (TimeoutError, CodexError, KeyError, TypeError, AttributeError, OSError):
                return ()
        return self._models

    def _fast_available(self):
        if self._fast_models is None:
            self.model_choices()
        return self.model in (self._fast_models or ())

    def cancel(self):
        self._abort.set()

    def _answer_request(self, msg, handler):
        method, params = msg["method"], msg.get("params", {})
        if params.get("threadId") != self.selected or params.get("turnId") != self.active:
            return
        result = handler(method, params) if handler else None
        if result is None:
            if method in ("item/commandExecution/requestApproval", "item/fileChange/requestApproval"):
                result = {"decision": "decline"}
            elif method == "item/permissions/requestApproval":
                result = {"permissions": {}, "scope": "turn"}
            elif method == "item/tool/requestUserInput":
                result = {"answers": {}}
            elif method == "mcpServer/elicitation/request":
                result = {"action": "decline", "content": None, "_meta": None}
            else:
                self.rpc.write({"id": msg["id"], "error": {"code": -32601, "message": "Unsupported in MayonakaVoice"}})
                return
        self.rpc.write({"id": msg["id"], "result": result})

    def turn(self, text, *, request_handler=None, ready=None, cancelled=None, casual=False,
             fast_tier=False, style=False, required_thread=None, accepted=None):
        if not text.strip():
            raise ValueError("Empty message")
        if required_thread is not None and not (required_thread and self.selected == self.attached == required_thread):
            raise CodexError("会话已切换，未发送指南。 / Session changed. The guide was not sent.")
        self._abort.clear()
        if cancelled is not None and cancelled.is_set():
            return ""
        self._new_casual = bool(casual and not self.selected)
        try:
            self.prepare()
        finally:
            self._new_casual = False
        if required_thread is not None and self.selected != required_thread:
            raise CodexError("会话已切换，未发送指南。 / Session changed. The guide was not sent.")
        messages = [{"type": "text", "text": text, "text_elements": []}]
        params = {"threadId": required_thread or self.selected, "input": messages}
        if required_thread is None and about_name(text):
            # Preserve ordinary work turns exactly, including instructions in other projects.
            messages.append({"type": "text", "text": NAME_NOTE, "text_elements": []})
        if fast_tier:
            if self._fast_available():
                # "serviceTier", "effort" and "model" persist in existing threads. Do not set them.
                params["serviceTierForTurn"] = "priority"
            else:
                self.event("fast_unavailable", self.model)
        if self._abort.is_set() or (cancelled is not None and cancelled.is_set()):
            return ""
        sent = monotonic()
        if ready:
            ready(sent)
        rsp = self.rpc.call("turn/start", params, timeout=45, preserve=True)
        self.active = rsp["turn"]["id"]
        try:
            if accepted is not None:
                accepted()
            return self._stream(request_handler)
        finally:
            self.active = ""

    def _stream(self, request_handler):
        phases, texts = {}, {}
        final = legacy = ""
        interrupted = None
        while True:
            if self._abort.is_set() and interrupted is None:
                self.rpc.send("turn/interrupt", {"threadId": self.selected, "turnId": self.active})
                interrupted = monotonic()
            if interrupted and monotonic() - interrupted > 8:
                self.close()
                raise CodexError("Interruption not confirmed. Check the session in Codex.")
            try:
                stamp, msg = self.rpc.pending.popleft() if self.rpc.pending else self.rpc.next(.12)
            except TimeoutError:
                continue
            method, p = msg.get("method"), msg.get("params", {})
            if not method:
                continue
            if "id" in msg:
                self._answer_request(msg, request_handler)
                continue
            if p.get("threadId") != self.selected:
                continue
            turn = p.get("turn", {})
            if (p.get("turnId") or turn.get("id")) != self.active:
                continue
            item = p.get("item", {})
            if method in ("item/started", "item/completed") and item.get("type") == "agentMessage":
                key = item["id"]
                phase = item.get("phase") or phases.get(key)
                phases[key] = phase
                if method == "item/completed":
                    body = item.get("text") or texts.get(key, "")
                    if phase == "final_answer":
                        final = body
                        self.event("answer", (body, stamp))
                    elif phase is None:
                        legacy = body
                    elif phase in ("commentary", "partial_answer"):
                        self.event("progress", body)
            elif method == "item/agentMessage/delta":
                key = p["itemId"]
                texts[key] = texts.get(key, "") + p["delta"]
                if phases.get(key) == "final_answer":
                    self.event("delta", (texts[key], stamp))
            elif method == "error" and not p.get("willRetry"):
                raise CodexError(p["error"].get("message", "Codex error"))
            elif method == "turn/completed":
                status = turn["status"]
                if status == "interrupted" or interrupted:
                    return ""
                if status != "completed":
                    raise CodexError((turn.get("error") or {}).get("message", status))
                if not final:
                    final = legacy
                    if not final:
                        candidates = [i for i in turn.get("items", []) if i.get("type") == "agentMessage"
                                      and i.get("phase") in (None, "final_answer")]
                        final = candidates[-1].get("text", "") if candidates else ""
                    if final:
                        self.event("answer", (final, stamp))
                return final

    def close(self):
        if self.rpc:
            self.rpc.close()
        self.rpc = None
        self._models = self._fast_models = None
        self.attached = ""
