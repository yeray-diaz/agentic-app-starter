"""Core API behaviour: health, readiness, request ids, auth gate, static token, errors."""

from __future__ import annotations


def test_health_and_ready(client):
    health = client.get("/api/health")
    assert health.status_code == 200
    body = health.json()
    assert body["ok"] is True and body["service"] == "agentic-app-starter"
    assert body["authRequired"] is False
    assert "version" in body and "schemaVersion" in body

    ready = client.get("/api/ready")
    assert ready.status_code == 200
    # "json" for the fallback store, "mongo" when MONGODB_URI is set (e.g. the Mongo integration job).
    assert ready.json()["ok"] is True and ready.json()["storage"] in ("json", "mongo")


def test_request_id_is_echoed_and_generated(client):
    res = client.get("/api/health", headers={"X-Request-ID": "my-rid-123"})
    assert res.headers["X-Request-ID"] == "my-rid-123"
    assert "X-Response-Time-ms" in res.headers

    generated = client.get("/api/health")
    assert len(generated.headers["X-Request-ID"]) == 12


def test_unknown_route_returns_json_404(client):
    res = client.get("/api/does-not-exist")
    assert res.status_code == 404
    assert "X-Request-ID" in res.headers


def test_domain_errors_are_translated(client, register_user, auth_headers):
    user = register_user()
    h = auth_headers(user["token"])
    assert client.get("/api/items/nope", headers=h).status_code == 404
    assert client.get("/api/items/nope", headers=h).json()["detail"] == "Item not found"

    dup = client.post("/api/auth/register", json={"email": "user1@example.com", "password": "password-123"})
    assert dup.status_code == 409

    bad_login = client.post("/api/auth/login", json={"email": "user1@example.com", "password": "wrong-password"})
    assert bad_login.status_code == 401


def test_local_workspace_is_used_when_auth_is_not_required(client):
    assert client.get("/api/auth/me").json()["mode"] == "local"
    created = client.post("/api/items", json={"title": "Local item"})
    assert created.status_code == 201
    listed = client.get("/api/items")
    assert [i["title"] for i in listed.json()] == ["Local item"]


def test_auth_gate_blocks_anonymous_requests(client, monkeypatch, register_user, auth_headers):
    monkeypatch.setenv("STARTER_REQUIRE_AUTH", "1")
    anon = client.get("/api/items")
    assert anon.status_code == 401
    assert "Authentication required" in anon.json()["detail"]
    assert client.get("/api/health").json()["authRequired"] is True

    user = register_user()
    h = auth_headers(user["token"])
    assert client.get("/api/items", headers=h).status_code == 200
    me = client.get("/api/auth/me", headers=h).json()
    assert me["authenticated"] is True and me["mode"] == "session" and me["required"] is True


def test_invalid_session_token_is_rejected(client, monkeypatch):
    monkeypatch.setenv("STARTER_REQUIRE_AUTH", "1")
    res = client.get("/api/items", headers={"Authorization": "Bearer not-a-real-token"})
    assert res.status_code == 401
    assert "Invalid or expired session" in res.json()["detail"]


def test_static_service_token_maps_to_local_workspace(client, monkeypatch):
    monkeypatch.setenv("STARTER_API_TOKEN", "service-token-for-tests")
    # Without the token, local mode is refused once a static token is configured.
    assert client.get("/api/items").status_code == 401
    h = {"Authorization": "Bearer service-token-for-tests"}
    assert client.get("/api/items", headers=h).status_code == 200
    me = client.get("/api/auth/me", headers=h).json()
    assert me["mode"] == "service" and me["authenticated"] is True
    created = client.post("/api/items", json={"title": "From service"}, headers=h)
    assert created.status_code == 201


def test_validation_errors_are_422(client):
    res = client.post("/api/items", json={"title": ""})
    assert res.status_code == 422
    res = client.post("/api/items", json={"title": "x", "dueDate": "28-12-2026"})
    assert res.status_code == 422


def test_cors_allows_localhost_in_local_mode(client):
    res = client.options(
        "/api/items",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
    )
    assert res.headers.get("access-control-allow-origin") == "http://localhost:5173"
