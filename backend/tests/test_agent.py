"""Agent plumbing: HS256 tool JWT boundary, tool registry, Agent Engine client, chat/tasks, memory SDK."""

from __future__ import annotations

import json
import sys
import time
import types
from types import SimpleNamespace

import jwt
import pytest

from app.errors import ServiceUnavailable
from app.repository import repo
from app.services import agent as agent_pkg
from app.services.agent import chat as chat_mod
from app.services.agent import engine as engine_mod
from app.services.agent import insight as insight_mod
from app.services.agent import memory_service, remote
from app.services.agent.engine import agent_engine
from app.services.agent.tools import TOOL_NAMES, run_tool
from app.tenancy import run_as, set_auth_mode, reset_auth_mode

TOOL_SECRET = "tool-secret-for-tests-0123456789abcdef"

AGENT_ENV = {
    "STARTER_AGENT_ENGINE_PROJECT_ID": "proj-test",
    "STARTER_AGENT_ENGINE_WORKSPACE_ID": "ws-test",
    "STARTER_AGENT_ENGINE_CLIENT_ID": "client-id",
    "STARTER_AGENT_ENGINE_CLIENT_SECRET": "client-secret",
    "STARTER_AGENT_ENGINE_BASE_URL": "https://engine.example.test",
    "STARTER_AGENT_TOOL_SECRET": TOOL_SECRET,
    "STARTER_AGENT_ENGINE_MEMORY": "0",
}


@pytest.fixture(autouse=True)
def _reset_engine():
    agent_engine._token = None
    agent_engine._expires_at = 0.0
    yield
    agent_engine._token = None
    agent_engine._expires_at = 0.0


@pytest.fixture
def agent_env(monkeypatch):
    for k, v in AGENT_ENV.items():
        monkeypatch.setenv(k, v)


class FakeResponse:
    def __init__(self, status_code=200, data=None, text="", json_error=False):
        self.status_code = status_code
        self._data = data if data is not None else {}
        self.text = text
        self._json_error = json_error

    def json(self):
        if self._json_error:
            raise ValueError("not json")
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def _tool_jwt(sub: str, scope: str = "agent_tool", secret: str = TOOL_SECRET, exp_offset: int = 900) -> str:
    now = int(time.time())
    return jwt.encode({"sub": sub, "scope": scope, "iat": now, "exp": now + exp_offset, "jti": "t1"}, secret, algorithm="HS256")


# ---------------------------------------------------------------- tool schemas / registry


def test_tool_schemas_stay_in_sync_with_registry():
    assert TOOL_NAMES == ["list_items", "create_item", "remember"]
    assert [t["function"]["name"] for t in agent_pkg.TOOLS] == TOOL_NAMES
    for t in agent_pkg.TOOLS:
        assert t["type"] == "function" and t["function"]["description"]
        assert t["function"]["parameters"]["type"] == "object"


def test_run_tool_crud_and_audit():
    mode_token = set_auth_mode("agent")
    try:
        from datetime import timedelta
        from app.clock import clock as _clock

        future = (_clock.today() + timedelta(days=2)).isoformat()
        assert json.loads(run_tool("list_items", {})) == {"count": 0, "items": []}
        created = run_tool("create_item", {"title": "Agent item", "dueDate": future, "priority": 1, "notes": "from tool"})
        assert created.startswith("Created item 'Agent item' (id ")
        listed = json.loads(run_tool("list_items", {"status": "open"}))
        assert listed["count"] == 1 and listed["items"][0]["title"] == "Agent item" and listed["items"][0]["dueDate"] == future

        invalid = run_tool("create_item", {"title": "Bad date", "dueDate": "30-12-2026"})
        assert invalid.startswith("Tool error: dueDate")
        assert run_tool("list_items", {"status": "weird"}).startswith("Tool error: status")
        assert run_tool("nope", {}) == "Unknown tool: nope"
        assert run_tool("remember", {"text": "Prefers morning focus"}) == "Noted — I'll remember that."
        assert run_tool("remember", {"text": "  "}).startswith("Tool error: text")

        calls = repo.list("agent_tool_calls")
        assert len(calls) == 8
        by_tool = {c["tool"]: c for c in calls}
        assert by_tool["create_item"]["ok"] is False and by_tool["create_item"]["actor"] == "agent"
        assert any(c["tool"] == "list_items" and c["ok"] is True for c in calls)

        from app.clock import clock
        from app.services.agent.context import context

        ctx = context(clock.now(repo), repo)
        assert ctx["items"]["stats"] == {"total": 1, "open": 1, "done": 0, "overdue": 0, "dueToday": 0}
        assert ctx["notes"][0]["text"] == "Prefers morning focus"
    finally:
        reset_auth_mode(mode_token)


def test_tool_audit_redacts_sensitive_args_and_is_tenant_scoped():
    with run_as("tenant-a"):
        run_tool("create_item", {"title": "A", "token": "secret-value"})
    with run_as("tenant-b"):
        assert repo.list("agent_tool_calls") == []
        assert run_tool("list_items", {}).startswith('{"count": 0')
        assert len(repo.list("agent_tool_calls")) == 1  # only tenant-b's own call
    with run_as("tenant-a"):
        rows = repo.list("agent_tool_calls")
        assert rows[0]["args"]["token"] == "[redacted]" and rows[0]["args"]["title"] == "A"


def test_tool_callback_endpoint_enforces_jwt(client, register_user, auth_headers, monkeypatch):
    user = register_user()
    uid = user["user"]["id"]
    h = auth_headers(user["token"])
    body = {"name": "create_item", "args": {"title": "Created by agent", "dueDate": "2026-12-31"}}

    # Not configured → 503.
    assert client.post("/api/agent/tool", json=body).status_code == 503

    monkeypatch.setenv("STARTER_AGENT_TOOL_SECRET", TOOL_SECRET)
    assert client.post("/api/agent/tool", json=body).status_code == 401
    assert client.post("/api/agent/tool", json=body, headers={"Authorization": "Bearer garbage"}).status_code == 401
    assert client.post("/api/agent/tool", json=body, headers={"Authorization": "Bearer " + _tool_jwt(uid, scope="admin")}).status_code == 401
    assert client.post("/api/agent/tool", json=body, headers={"Authorization": "Bearer " + _tool_jwt(uid, exp_offset=-10)}).status_code == 401
    assert client.post("/api/agent/tool", json=body, headers={"Authorization": "Bearer " + _tool_jwt(uid, secret="wrong-secret-0123456789abcdef-0123456789")}).status_code == 401

    ok = client.post("/api/agent/tool", json=body, headers={"Authorization": "Bearer " + _tool_jwt(uid)})
    assert ok.status_code == 200
    assert ok.json()["result"].startswith("Created item 'Created by agent'")

    items = client.get("/api/items", headers=h).json()
    assert [i["title"] for i in items] == ["Created by agent"]
    from app.repository import repo as store_repo

    assert store_repo.list_global("items")[0]["userId"] == uid

    calls = client.get("/api/agent/tool-calls", headers=h).json()
    assert len(calls) == 1 and calls[0]["tool"] == "create_item" and calls[0]["ok"] is True and calls[0]["actor"] == "agent"

    # Another tenant is unaffected.
    other = register_user(email="other@example.com")
    assert client.get("/api/items", headers=auth_headers(other["token"])).json() == []


# ---------------------------------------------------------------- remote payload + engine client


def test_tool_token_and_payload(agent_env, monkeypatch):
    monkeypatch.setenv("STARTER_APP_URL", "https://app.example.com")
    with run_as("user-42"):
        token = remote.tool_token()
        claims = jwt.decode(token, TOOL_SECRET, algorithms=["HS256"])
        assert claims["sub"] == "user-42" and claims["scope"] == "agent_tool" and claims["exp"] - claims["iat"] == 900 and claims["jti"]
        assert remote.tool_endpoint() == "https://app.example.com/api/agent/tool"
        payload = remote.build_payload("hi", task="chat", snapshot={"a": 1}, session_id="s-1", turn_id="t-1", memory_context="mem")
        assert payload["app_user_id"] == "user-42" and payload["app_session_id"] == "s-1" and payload["turn_id"] == "t-1"
        assert payload["memory_context"] == "mem" and payload["task"] == "chat" and payload["snapshot"] == {"a": 1}
        assert jwt.decode(payload["tool_token"], TOOL_SECRET, algorithms=["HS256"])["sub"] == "user-42"
        # Reserved gateway fields are not used for end-user identity.
        assert "user_id" not in payload and "session_id" not in payload


def test_tool_token_requires_secret(monkeypatch):
    with run_as("u"):
        with pytest.raises(ServiceUnavailable):
            remote.tool_token()


def test_engine_invoke_success_retries_401_and_sets_session_header(agent_env, monkeypatch):
    assert engine_mod.configured() is True
    calls: list[dict] = []
    state = {"invoke_count": 0}

    def fake_post(url, **kwargs):
        calls.append({"url": url, **kwargs})
        if url.endswith("/api/v1/oauth/token"):
            assert kwargs["auth"] == ("client-id", "client-secret") and kwargs["data"] == {"grant_type": "client_credentials"}
            return FakeResponse(200, {"access_token": "sa-token", "expires_in": 3600})
        state["invoke_count"] += 1
        if state["invoke_count"] == 1:
            return FakeResponse(401, {"detail": "expired"})
        return FakeResponse(200, {"success": True, "response": "  hello from agent  "})

    monkeypatch.setattr(engine_mod.httpx, "post", fake_post)
    reply = agent_engine.invoke({"message": "hi"}, session_id="sess-1")
    assert reply == "hello from agent"

    invoke_calls = [c for c in calls if c["url"].endswith("/invoke")]
    assert len(invoke_calls) == 2 and len([c for c in calls if c["url"].endswith("/oauth/token")]) == 2
    first = invoke_calls[0]
    assert first["url"] == "https://engine.example.test/api/v1/projects/proj-test/workspaces/ws-test/invoke"
    assert first["headers"]["X-Session-ID"] == "sess-1" and first["headers"]["Accept"] == engine_mod.API_CONTRACT
    assert first["headers"]["Authorization"] == "Bearer sa-token" and first["json"] == {"message": "hi"}


def test_engine_invoke_error_paths(agent_env, monkeypatch):
    def post_token(url, **kwargs):
        return FakeResponse(200, {"access_token": "sa-token", "expires_in": 3600})

    def run_with(invoke_response):
        def fake_post(url, **kwargs):
            if url.endswith("/oauth/token"):
                return post_token(url, **kwargs)
            return invoke_response

        monkeypatch.setattr(engine_mod.httpx, "post", fake_post)
        return agent_engine.invoke({"message": "hi"})

    with pytest.raises(ServiceUnavailable, match="couldn't complete"):
        run_with(FakeResponse(200, {"success": False, "error": "model error"}))
    with pytest.raises(ServiceUnavailable, match="couldn't complete"):
        run_with(FakeResponse(500, {}, text="boom"))
    with pytest.raises(ServiceUnavailable, match="invalid response"):
        run_with(FakeResponse(200, json_error=True))
    with pytest.raises(ServiceUnavailable, match="empty reply"):
        run_with(FakeResponse(200, {"success": True, "response": "   "}))

    def network_error(url, **kwargs):
        if url.endswith("/oauth/token"):
            return FakeResponse(200, {"access_token": "sa-token", "expires_in": 3600})
        raise RuntimeError("connection refused")

    monkeypatch.setattr(engine_mod.httpx, "post", network_error)
    with pytest.raises(ServiceUnavailable, match="unavailable"):
        agent_engine.invoke({"message": "hi"})


def test_engine_invoke_unconfigured_raises_503(monkeypatch):
    monkeypatch.delenv("STARTER_AGENT_ENGINE_PROJECT_ID", raising=False)
    assert engine_mod.configured() is False
    with pytest.raises(ServiceUnavailable, match="Atlas Agent Engine"):
        agent_engine.invoke({"message": "hi"})


# ---------------------------------------------------------------- chat / structured tasks via HTTP


def test_agent_endpoints_unconfigured_return_503(client, register_user, auth_headers):
    h = auth_headers(register_user()["token"])
    assert client.get("/api/agent/status", headers=h).json()["mode"] == "unconfigured"
    chat = client.post("/api/agent/chat", json={"message": "hello"}, headers=h)
    assert chat.status_code == 503 and "Atlas Agent Engine" in chat.json()["detail"]
    assert client.post("/api/agent/summary", headers=h).status_code == 503
    assert client.get("/api/agent/insight", headers=h).status_code == 503


def test_chat_archives_turns_rotates_session_and_sends_payload(client, register_user, auth_headers, agent_env, monkeypatch):
    user = register_user(name="Ada")
    uid = user["user"]["id"]
    h = auth_headers(user["token"])
    captured: list[dict] = []

    def fake_invoke(payload, timeout=90.0, session_id=None):
        captured.append({"payload": payload, "session_id": session_id, "timeout": timeout})
        return f"Reply #{len(captured)}"

    monkeypatch.setattr(agent_engine, "invoke", fake_invoke)
    res = client.post("/api/agent/chat", json={"message": "  What is open?  "}, headers=h)
    assert res.status_code == 200 and res.json() == {"reply": "Reply #1", "mode": "llm"}

    first = captured[0]
    assert first["payload"]["message"] == "What is open?" and first["payload"]["task"] == "chat"
    assert first["payload"]["app_user_id"] == uid and first["session_id"].startswith("st-")
    assert first["payload"]["app_session_id"] == first["session_id"]
    assert jwt.decode(first["payload"]["tool_token"], TOOL_SECRET, algorithms=["HS256"])["sub"] == uid
    assert first["payload"]["snapshot"]["profile"]["name"] == "Ada"
    assert first["payload"]["memory_context"] == ""  # memory disabled in agent_env

    history = client.get("/api/agent/history", headers=h).json()
    assert [(m["role"], m["text"]) for m in history] == [("user", "What is open?"), ("assistant", "Reply #1")]

    # Insight context is forwarded to the agent so short replies land in context.
    client.post("/api/agent/chat", json={"message": "yes", "insightContext": "Three items are overdue."}, headers=h)
    assert "Three items are overdue." in captured[1]["payload"]["message"] and "User reply: yes" in captured[1]["payload"]["message"]
    assert captured[1]["session_id"] == first["session_id"]  # stable session per user

    # Clearing history archives + rotates the X-Session-ID.
    assert client.delete("/api/agent/history", headers=h).status_code == 200
    assert client.get("/api/agent/history", headers=h).json() == []
    client.post("/api/agent/chat", json={"message": "fresh start"}, headers=h)
    assert captured[2]["session_id"] != first["session_id"]

    assert client.post("/api/agent/chat", json={"message": "   "}, headers=h).status_code == 422
    status = client.get("/api/agent/status", headers=h).json()
    assert status["mode"] == "llm" and status["model"] == "agent-engine:ws-test" and status["name"] == "Ada"


def test_structured_json_summary_task(client, register_user, auth_headers, agent_env, monkeypatch):
    h = auth_headers(register_user()["token"])
    seen: list[dict] = []
    reply = '```json\n{"headline": "One item due today", "body": "You have one open item due today. Start with it.", "highlights": ["1 open", "0 overdue", "", "extra"]}\n```'

    def fake_invoke(payload, timeout=90.0, session_id=None):
        seen.append(payload)
        return reply

    monkeypatch.setattr(agent_engine, "invoke", fake_invoke)
    res = client.post("/api/agent/summary", headers=h)
    assert res.status_code == 200
    body = res.json()
    assert body["headline"] == "One item due today" and body["highlights"] == ["1 open", "0 overdue", "extra"]
    assert body["generatedAt"] and seen[0]["task"] == "summary" and "Return ONLY a JSON object" in seen[0]["message"]

    monkeypatch.setattr(agent_engine, "invoke", lambda payload, timeout=90.0, session_id=None: "no json here")
    bad = client.post("/api/agent/summary", headers=h)
    assert bad.status_code == 503 and "invalid summary" in bad.json()["detail"]


def test_insight_structured_task_is_validated_and_cached(client, register_user, auth_headers, agent_env, monkeypatch):
    h = auth_headers(register_user()["token"])
    calls: list[dict] = []
    reply = json.dumps(
        {
            "title": "Nothing due yet",
            "message": "Your workspace is empty today. What is one thing worth adding?",
            "tone": "focus",
            "chips": [{"label": "Add an item", "prompt": "Add an item"}, {"label": "Plan", "prompt": "Plan my day"}],
        }
    )

    def fake_invoke(payload, timeout=90.0, session_id=None):
        calls.append(payload)
        return reply

    monkeypatch.setattr(agent_engine, "invoke", fake_invoke)
    first = client.get("/api/agent/insight?surface=dashboard", headers=h)
    assert first.status_code == 200
    body = first.json()
    assert body["surface"] == "dashboard" and body["surfaceLabel"] == "Dashboard" and body["title"] == "Nothing due yet"
    assert body["tone"] == "focus" and len(body["chips"]) == 2 and body["generatedAt"]
    assert calls[0]["task"] == "insight" and calls[0]["app_session_id"].startswith("insight-")

    # Same state + time bucket → served from the per-user cache, no second agent call.
    second = client.get("/api/agent/insight?surface=dashboard", headers=h)
    assert second.status_code == 200 and second.json()["title"] == "Nothing due yet" and len(calls) == 1

    # A different surface has its own signature → one new call, cached afterwards.
    items_insight = client.get("/api/agent/insight?surface=items", headers=h)
    assert items_insight.status_code == 200 and items_insight.json()["surfaceLabel"] == "Items"
    assert calls[-1]["app_session_id"].startswith("insight-") and len(calls) == 2
    client.get("/api/agent/insight?surface=items", headers=h)
    assert len(calls) == 2
    # Unknown surfaces fall back to the (cached) dashboard insight.
    fallback = client.get("/api/agent/insight?surface=unknown", headers=h)
    assert fallback.json()["surface"] == "dashboard" and len(calls) == 2

    # Invalid insight JSON → 503 (no fabricated fallback).
    monkeypatch.setattr(agent_engine, "invoke", lambda payload, timeout=90.0, session_id=None: '{"title": "", "message": "x"}')
    bad = client.get("/api/agent/insight?surface=items&date=2026-12-28", headers=h)
    assert bad.status_code == 503 and "insight was invalid" in bad.json()["detail"]

    # Other users have their own cache (the invalid reply is returned to them too, proving isolation).
    other = register_user(email="other@example.com")
    assert client.get("/api/agent/insight?surface=dashboard", headers=auth_headers(other["token"])).status_code == 503


def test_agent_snapshot_endpoint(client, register_user, auth_headers):
    user = register_user(name="Snap", timezone="Europe/Madrid")
    h = auth_headers(user["token"])
    client.put("/api/settings", json={"name": "Snap", "timezone": "Europe/Madrid"}, headers=h)
    client.post("/api/items", json={"title": "Visible to agent", "dueDate": "2030-01-01"}, headers=h)
    snap = client.get("/api/agent/snapshot", headers=h).json()
    assert snap["profile"] == {"name": "Snap", "timezone": "Europe/Madrid", "onboarded": True}
    assert snap["items"]["rows"][0]["title"] == "Visible to agent"
    assert snap["calendar"] == {"connected": False, "provider": "google", "events": []}  # scaffold:calendar
    assert snap["today"] == snap["today"][:10] and "hour" in snap


# ---------------------------------------------------------------- hosted memory SDK pattern


def _fake_memory_sdk(calls: dict):
    class FakeContext:
        def __init__(self, user_id, session_id=None):
            self.user_id = user_id
            self.session_id = session_id

    class FakeHandle:
        def __init__(self, ctx):
            self.ctx = ctx

        def build_context(self, query, user_id, max_tokens):
            calls.setdefault("build", []).append({"query": query, "user_id": user_id, "max_tokens": max_tokens, "ctx_user": self.ctx.user_id})
            return SimpleNamespace(formatted_context="User prefers tea in the morning.")

        def record_turn(self, role, content, session_id, idempotency_key):
            calls.setdefault("turn", []).append({"role": role, "content": content, "session_id": session_id, "idempotency_key": idempotency_key, "ctx_user": self.ctx.user_id})

        def save_semantic(self, text, label, user_id, source, metadata):
            calls.setdefault("save", []).append({"text": text, "label": label, "user_id": user_id, "source": source, "metadata": metadata, "ctx_user": self.ctx.user_id})
            return SimpleNamespace(acknowledged=True)

    class FakeMemory:
        def __init__(self, service_account_token, project_id, base_url):
            calls.setdefault("init", []).append({"service_account_token": service_account_token, "project_id": project_id, "base_url": base_url})

        def bind(self, ctx):
            calls.setdefault("bind", []).append({"user_id": ctx.user_id, "session_id": ctx.session_id})
            return FakeHandle(ctx)

        def close(self):
            calls["closed"] = calls.get("closed", 0) + 1

    module = types.ModuleType("agent_engine_sdk_memory")
    module.Memory = FakeMemory
    module.MemoryRequestContext = FakeContext
    return module


def test_memory_service_scopes_every_call_to_the_end_user(agent_env, monkeypatch):
    monkeypatch.delenv("STARTER_AGENT_ENGINE_MEMORY", raising=False)  # default on when Agent Engine is configured
    calls: dict = {}
    monkeypatch.setitem(sys.modules, "agent_engine_sdk_memory", _fake_memory_sdk(calls))
    monkeypatch.setattr(memory_service.agent_engine, "access_token", lambda: "sa-token")
    assert memory_service.configured() is True

    assert memory_service.build_context("what do I like?", session_id="sess-1", user_id="user-a") == "User prefers tea in the morning."
    memory_service.record_turn("user", "I like tea", session_id="sess-1", idempotency_key="k1", user_id="user-a")
    assert memory_service.save_fact("Likes tea", user_id="user-a") is True

    assert calls["init"] == [
        {"service_account_token": "sa-token", "project_id": "proj-test", "base_url": "https://engine.example.test"}
    ] * 3
    assert calls["bind"] == [{"user_id": "user-a", "session_id": "sess-1"}, {"user_id": "user-a", "session_id": "sess-1"}, {"user_id": "user-a", "session_id": None}]
    assert calls["build"][0]["user_id"] == "user-a" and calls["build"][0]["ctx_user"] == "user-a"
    assert calls["turn"][0]["content"] == "I like tea" and calls["turn"][0]["idempotency_key"] == "k1"
    saved = calls["save"][0]
    assert saved["user_id"] == "user-a" and saved["source"] == "agentic-app-starter" and saved["label"].startswith("note-")
    assert saved["metadata"] == {"type": "agent_note"}
    assert calls["closed"] == 3

    # Recall requires a session id (semantic memory is bound to a conversation session).
    assert memory_service.build_context("anything", user_id="user-a") == ""
    assert calls["closed"] == 3


def test_memory_service_is_best_effort_and_can_be_disabled(agent_env, monkeypatch):
    monkeypatch.delenv("STARTER_AGENT_ENGINE_MEMORY", raising=False)
    monkeypatch.setattr(memory_service.agent_engine, "access_token", lambda: "sa-token")

    class BrokenMemory:
        def __init__(self, **kwargs):
            pass

        def bind(self, ctx):
            raise RuntimeError("memory down")

    module = types.ModuleType("agent_engine_sdk_memory")
    module.Memory = BrokenMemory
    module.MemoryRequestContext = lambda **kwargs: kwargs
    monkeypatch.setitem(sys.modules, "agent_engine_sdk_memory", module)
    assert memory_service.build_context("q", session_id="s", user_id="u") == ""
    memory_service.record_turn("user", "hi", session_id="s", idempotency_key="k", user_id="u")
    assert memory_service.save_fact("fact", user_id="u") is False

    monkeypatch.setenv("STARTER_AGENT_ENGINE_MEMORY", "0")
    assert memory_service.configured() is False
    assert memory_service.build_context("q", session_id="s", user_id="u") == ""
    assert memory_service.save_fact("fact", user_id="u") is False


# ---------------------------------------------------------------- multi-conversation management


def test_conversations_create_list_close_delete_and_isolated_sessions(client, register_user, auth_headers, agent_env, monkeypatch):
    user = register_user(name="Ada")
    h = auth_headers(user["token"])
    captured: list[dict] = []

    def fake_invoke(payload, timeout=90.0, session_id=None):
        captured.append({"payload": payload, "session_id": session_id})
        return f"Reply #{len(captured)}"

    monkeypatch.setattr(agent_engine, "invoke", fake_invoke)

    first = client.post("/api/agent/conversations", json={}, headers=h)
    assert first.status_code == 200
    first_conv = first.json()
    assert first_conv["title"] == "New conversation" and first_conv["closed"] is False and first_conv["messageCount"] == 0
    second = client.post("/api/agent/conversations", json={"title": "Research thread"}, headers=h)
    second_conv = second.json()
    assert second_conv["title"] == "Research thread"

    chatted = client.post("/api/agent/chat", json={"message": "Hello first thread", "conversationId": first_conv["id"]}, headers=h)
    assert chatted.status_code == 200
    client.post("/api/agent/chat", json={"message": "Hello second thread", "conversationId": second_conv["id"]}, headers=h)
    assert captured[0]["session_id"] != captured[1]["session_id"]
    assert captured[0]["session_id"].startswith("st-") and captured[1]["session_id"].startswith("st-")

    # Messages are scoped per conversation; the first conversation got an automatic title.
    first_messages = client.get(f"/api/agent/conversations/{first_conv['id']}/messages", headers=h).json()
    second_messages = client.get(f"/api/agent/conversations/{second_conv['id']}/messages", headers=h).json()
    assert [m["text"] for m in first_messages] == ["Hello first thread", "Reply #1"]
    assert [m["text"] for m in second_messages] == ["Hello second thread", "Reply #2"]

    listed = client.get("/api/agent/conversations", headers=h).json()
    by_id = {c["id"]: c for c in listed}
    assert set(by_id) == {first_conv["id"], second_conv["id"]}
    assert by_id[first_conv["id"]]["title"] == "Hello first thread"
    assert by_id[first_conv["id"]]["messageCount"] == 2 and by_id[first_conv["id"]]["preview"] == "Reply #1"

    # Closing makes the conversation read-only but still listable.
    closed = client.post(f"/api/agent/conversations/{first_conv['id']}/close", headers=h)
    assert closed.status_code == 200 and closed.json()["closed"] is True and closed.json()["closedAt"]
    rejected = client.post("/api/agent/chat", json={"message": "Can I still talk?", "conversationId": first_conv["id"]}, headers=h)
    assert rejected.status_code == 409 and "closed" in rejected.json()["detail"].lower()

    # Deleting removes the conversation and its archived messages.
    assert client.delete(f"/api/agent/conversations/{first_conv['id']}", headers=h).status_code == 200
    assert client.get(f"/api/agent/conversations/{first_conv['id']}/messages", headers=h).status_code == 404
    remaining = client.get("/api/agent/conversations", headers=h).json()
    assert [c["id"] for c in remaining] == [second_conv["id"]]
    assert client.get(f"/api/agent/conversations/{second_conv['id']}/messages", headers=h).json() == second_messages

    # Another tenant cannot see or touch these conversations.
    other = register_user(email="other@example.com")
    other_headers = auth_headers(other["token"])
    assert client.get("/api/agent/conversations", headers=other_headers).json() == []
    assert client.get(f"/api/agent/conversations/{second_conv['id']}/messages", headers=other_headers).status_code == 404
    assert client.delete(f"/api/agent/conversations/{second_conv['id']}", headers=other_headers).status_code == 404


def test_legacy_messages_migrate_into_a_default_conversation(client, register_user, auth_headers):
    user = register_user()
    h = auth_headers(user["token"])
    with run_as(user["user"]["id"]):
        repo.insert(
            "agent_messages",
            {"role": "user", "text": "Legacy question", "date": "2026-12-28", "ts": "2026-12-28T10:00:00+00:00"},
        )
        repo.insert(
            "agent_messages",
            {"role": "assistant", "text": "Legacy reply", "date": "2026-12-28", "ts": "2026-12-28T10:00:01+00:00"},
        )
    conversations = client.get("/api/agent/conversations", headers=h).json()
    assert len(conversations) == 1 and conversations[0]["title"] == "Legacy question" and conversations[0]["messageCount"] == 2
    legacy = client.get("/api/agent/history", headers=h).json()
    assert [(m["role"], m["text"]) for m in legacy] == [("user", "Legacy question"), ("assistant", "Legacy reply")]
    scoped = client.get(f"/api/agent/conversations/{conversations[0]['id']}/messages", headers=h).json()
    assert [(m["role"], m["text"]) for m in scoped] == [("user", "Legacy question"), ("assistant", "Legacy reply")]


# ---------------------------------------------------------------- streaming chat


class _FakeStreamContext:
    def __init__(self, status_code=200, lines=None, body=b""):
        self.status_code = status_code
        self._lines = lines or []
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def iter_lines(self):
        return iter(self._lines)

    def read(self):
        return self._body


def test_engine_stream_parses_sse_chunks_done_and_errors(agent_env, monkeypatch):
    def fake_post(url, **kwargs):
        return FakeResponse(200, {"access_token": "sa-token", "expires_in": 3600})

    lines = [
        'data: {"chunk_type":"step","content":"tool running"}',
        "",
        'data: {"chunk_type":"text","content":"Hello"}',
        'data: {"chunk_type":"text","content":" world"}',
        'data: {"chunk_type":"done","content":""}',
    ]
    seen = {}

    def fake_stream(method, url, **kwargs):
        seen.update({"method": method, "url": url, "kwargs": kwargs})
        return _FakeStreamContext(200, lines=lines)

    monkeypatch.setattr(engine_mod.httpx, "post", fake_post)
    monkeypatch.setattr(engine_mod.httpx, "stream", fake_stream)
    chunks = list(agent_engine.stream({"message": "hi"}, session_id="sess-1"))
    assert chunks == ["Hello", " world"]
    assert seen["method"] == "POST" and seen["url"].endswith("/invokeStream")
    assert seen["kwargs"]["headers"]["X-Session-ID"] == "sess-1"
    assert seen["kwargs"]["headers"]["Accept"] == engine_mod.API_CONTRACT

    err = _FakeStreamContext(200, lines=['data: {"chunk_type":"error","content":"boom"}'])
    monkeypatch.setattr(engine_mod.httpx, "stream", lambda *a, **k: err)
    with pytest.raises(ServiceUnavailable, match="complete that turn"):
        list(agent_engine.stream({"message": "hi"}))

    bad_status = _FakeStreamContext(500, body=b"server error")
    monkeypatch.setattr(engine_mod.httpx, "stream", lambda *a, **k: bad_status)
    with pytest.raises(ServiceUnavailable, match="complete that turn"):
        list(agent_engine.stream({"message": "hi"}))


def test_chat_stream_endpoint_emits_deltas_and_archives_final_reply(client, register_user, auth_headers, agent_env, monkeypatch):
    import json as _json

    user = register_user(name="Ada")
    h = auth_headers(user["token"])
    conv = client.post("/api/agent/conversations", json={}, headers=h).json()
    captured: list[dict] = []

    def fake_stream(payload, timeout=90.0, session_id=None):
        captured.append({"payload": payload, "session_id": session_id})
        yield "Hello"
        yield " "
        yield "world"

    monkeypatch.setattr(agent_engine, "stream", fake_stream)
    res = client.post("/api/agent/chat/stream", json={"message": "Hi there", "conversationId": conv["id"]}, headers=h)
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/event-stream")
    events = [_json.loads(line[5:].strip()) for line in res.text.splitlines() if line.startswith("data:")]
    assert events[:3] == [
        {"type": "delta", "text": "Hello"},
        {"type": "delta", "text": " "},
        {"type": "delta", "text": "world"},
    ]
    assert events[-1]["type"] == "done" and events[-1]["reply"] == "Hello world" and events[-1]["conversationId"] == conv["id"]
    assert captured[0]["payload"]["message"] == "Hi there"
    assert captured[0]["session_id"].startswith("st-")
    assert captured[0]["payload"]["app_conversation_id"] == conv["id"]
    history = client.get(f"/api/agent/conversations/{conv['id']}/messages", headers=h).json()
    assert [(m["role"], m["text"]) for m in history] == [("user", "Hi there"), ("assistant", "Hello world")]

    # A failing upstream stream becomes an SSE error event instead of dropping the connection silently.
    def failing_stream(payload, timeout=90.0, session_id=None):
        raise ServiceUnavailable("upstream failed")
        yield ""

    monkeypatch.setattr(agent_engine, "stream", failing_stream)
    res2 = client.post("/api/agent/chat/stream", json={"message": "Again", "conversationId": conv["id"]}, headers=h)
    events2 = [_json.loads(line[5:].strip()) for line in res2.text.splitlines() if line.startswith("data:")]
    assert events2 == [{"type": "error", "detail": "upstream failed"}]


def test_insight_prompts_are_surface_specific_and_avoid_recent_repeats(client, register_user, auth_headers, agent_env, monkeypatch):
    user = register_user()
    uid = user["user"]["id"]
    h = auth_headers(user["token"])
    calls: list[dict] = []
    replies = [
        json.dumps({"title": "First dashboard read", "message": "Look at the overdue item. What next?", "tone": "focus", "chips": []}),
        json.dumps({"title": "Items-specific read", "message": "Two open items share a date. Which matters first?", "tone": "nudge", "chips": []}),
        json.dumps({"title": "Fresh dashboard read", "message": "A new pattern appeared today. What changed?", "tone": "reflect", "chips": []}),
    ]

    def fake_invoke(payload, timeout=90.0, session_id=None):
        calls.append(payload)
        return replies[len(calls) - 1]

    monkeypatch.setattr(agent_engine, "invoke", fake_invoke)
    first = client.get("/api/agent/insight?surface=dashboard", headers=h)
    assert first.status_code == 200 and first.json()["title"] == "First dashboard read"
    assert "Focus on the item list" not in calls[0]["message"]
    assert "Already shown to this user" not in calls[0]["message"]

    second = client.get("/api/agent/insight?surface=items", headers=h)
    assert second.status_code == 200 and second.json()["title"] == "Items-specific read"
    assert "Focus on the item list" in calls[1]["message"]
    assert "Already shown to this user" in calls[1]["message"] and "First dashboard read" in calls[1]["message"]

    # Rotate the cached dashboard insight after its short TTL; the prompt includes the previous read
    # and the stored history keeps it for future variety checks.
    with run_as(uid):
        row = next(r for r in repo.list("agent_insights") if r.get("surface") == "dashboard")
        repo.update("agent_insights", row["id"], {"cachedAt": "2020-01-01T00:00:00+00:00"})
    third = client.get("/api/agent/insight?surface=dashboard", headers=h)
    assert third.status_code == 200 and third.json()["title"] == "Fresh dashboard read"
    assert len(calls) == 3
    assert "First dashboard insight" in calls[2]["message"] or "First dashboard read" in calls[2]["message"]
    with run_as(uid):
        row = next(r for r in repo.list("agent_insights") if r.get("surface") == "dashboard")
        assert row["insight"]["title"] == "Fresh dashboard read"
        assert any(item.get("title") == "First dashboard read" for item in row.get("history") or [])
