"""Rate limiter unit + middleware behaviour; event bus persistence + sanitisation."""

from __future__ import annotations

from app import ratelimit


def test_tick_allows_up_to_limit_then_blocks_with_retry_after():
    ratelimit.reset()
    assert ratelimit.tick("auth", "ip:1.2.3.4", 2, 60, now=100.0) == (True, 0)
    assert ratelimit.tick("auth", "ip:1.2.3.4", 2, 60, now=101.0) == (True, 0)
    allowed, retry_after = ratelimit.tick("auth", "ip:1.2.3.4", 2, 60, now=102.0)
    assert allowed is False and retry_after == 59
    # Different key is independent.
    assert ratelimit.tick("auth", "ip:5.6.7.8", 2, 60, now=102.0) == (True, 0)
    # Window resets.
    assert ratelimit.tick("auth", "ip:1.2.3.4", 2, 60, now=161.0) == (True, 0)


def test_classify_buckets(monkeypatch):
    assert ratelimit.classify("POST", "/api/auth/login")[0] == "auth"
    assert ratelimit.classify("GET", "/api/auth/oauth/google/start")[0] == "oauth"  # scaffold:oauth
    assert ratelimit.classify("POST", "/api/agent/chat")[0] == "agent"  # scaffold:agent
    assert ratelimit.classify("POST", "/api/agent/tool")[0] == "agent_tool"  # scaffold:agent
    assert ratelimit.classify("POST", "/api/analytics/events")[0] == "analytics"  # scaffold:analytics
    assert ratelimit.classify("GET", "/api/items")[0] == "api"
    monkeypatch.setenv("STARTER_RATE_LIMIT_API", "42")
    assert ratelimit.classify("GET", "/api/items")[1] == 42
    monkeypatch.setenv("STARTER_RATE_LIMIT", "0")
    assert ratelimit.enabled() is False


def test_middleware_returns_429_with_headers(client, monkeypatch):
    monkeypatch.setenv("STARTER_RATE_LIMIT", "1")
    monkeypatch.setenv("STARTER_RATE_LIMIT_AUTH", "2")
    ratelimit.reset()
    for _ in range(2):
        assert client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "wrong-password"}).status_code == 401
    blocked = client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "wrong-password"})
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1
    assert "X-Request-ID" in blocked.headers
    # Other buckets are unaffected; health is never limited.
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/items").status_code == 200


def test_sanitize_redacts_credentials_and_bounds_sizes():
    from app.eventlog import sanitize

    out = sanitize(
        {
            "password": "hunter2",
            "nested": {"apiKey": "k", "Authorization": "Bearer x", "list": list(range(100))},
            "title": "x" * 700,
            "count": 3,
            "ok": True,
            "nothing": None,
            "obj": object(),
        }
    )
    assert out["password"] == "[redacted]"
    assert out["nested"]["apiKey"] == "[redacted]" and out["nested"]["Authorization"] == "[redacted]"
    assert len(out["nested"]["list"]) == 50
    assert len(out["title"]) == 500
    assert out["count"] == 3 and out["ok"] is True and out["nothing"] is None
    assert isinstance(out["obj"], str)


def test_bus_publish_is_persisted_with_request_context(client, register_user, auth_headers):
    from app.events import bus
    from app.eventlog import is_installed

    assert is_installed() is True
    user = register_user()
    h = auth_headers(user["token"])
    client.post("/api/items", json={"title": "Persisted"}, headers=h)
    events = client.get("/api/events", headers=h).json()
    assert len(events) == 1
    ev = events[0]
    assert ev["type"] == "ItemCreated" and ev["actor"] == "session" and ev["requestId"] and ev["payload"]["status"] == "open"

    # Direct publish inside the user's tenant records sensitive keys redacted.
    from app.tenancy import run_as

    with run_as(user["user"]["id"]):
        bus.publish("CustomEvent", password="secret", token="t", safe="ok")
    rows = [e for e in client.get("/api/events", headers=h).json() if e["type"] == "CustomEvent"]
    assert rows[0]["payload"] == {"password": "[redacted]", "token": "[redacted]", "safe": "ok"}


def test_event_persistence_can_be_disabled(client, monkeypatch, register_user, auth_headers):
    monkeypatch.setenv("STARTER_EVENT_LOG", "0")
    user = register_user()
    h = auth_headers(user["token"])
    client.post("/api/items", json={"title": "Not persisted"}, headers=h)
    assert client.get("/api/events", headers=h).json() == []
    from app.events import bus

    assert [e.name for e in bus.history] == ["ItemCreated"]  # still published in-process
