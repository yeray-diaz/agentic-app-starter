"""Email/password accounts, PBKDF2 hashing, hashed sessions, account lifecycle."""

from __future__ import annotations

from app.services import auth as auth_service


def test_password_hashing_uses_pbkdf2_with_salt():
    stored = auth_service.hash_password("correct horse battery")
    assert stored.startswith("pbkdf2_sha256$210000$")
    assert "correct horse battery" not in stored
    assert auth_service.verify_password("correct horse battery", stored)
    assert not auth_service.verify_password("wrong", stored)
    assert auth_service.hash_password("correct horse battery") != stored  # per-user salt
    assert not auth_service.verify_password("x", "not-a-valid-hash")


def test_register_login_me_logout_flow(client, register_user, auth_headers):
    reg = register_user(email="Alice@Example.com", name="Alice")
    assert reg["user"]["email"] == "alice@example.com"
    assert reg["user"]["hasPassword"] is True and reg["user"]["providers"] == []
    token = reg["token"]
    h = auth_headers(token)

    me = client.get("/api/auth/me", headers=h).json()
    assert me["authenticated"] is True and me["mode"] == "session" and me["user"]["name"] == "Alice"

    # Sessions store only a hash of the token, never the token itself.
    sessions = auth_service.default_repo.list_global("sessions")
    assert len(sessions) == 1 and sessions[0]["tokenHash"] != token and len(sessions[0]["tokenHash"]) == 64

    login = client.post("/api/auth/login", json={"email": "alice@example.com", "password": "password-123"})
    assert login.status_code == 200 and login.json()["token"] != token

    assert client.post("/api/auth/logout", headers=h).status_code == 200
    assert client.get("/api/auth/me", headers=h).json()["mode"] == "invalid"
    assert client.get("/api/items", headers=h).status_code == 401


def test_register_validation(client):
    assert client.post("/api/auth/register", json={"email": "not-an-email", "password": "password-123"}).status_code == 422
    assert client.post("/api/auth/register", json={"email": "a@example.com", "password": "short"}).status_code == 422
    assert client.post("/api/auth/register", json={"email": "a@example.com", "password": "password-123", "timezone": "Mars/Olympus"}).status_code == 422
    ok = client.post("/api/auth/register", json={"email": "a@example.com", "password": "password-123"})
    assert ok.status_code == 201


def test_new_account_gets_default_settings_row(client, register_user, auth_headers):
    user = register_user(name="Bob", timezone="Europe/Madrid")
    settings = client.get("/api/settings", headers=auth_headers(user["token"])).json()
    assert settings["stored"] is True and settings["onboarded"] is False
    assert settings["name"] == "Bob" and settings["timezone"] == "Europe/Madrid"


def test_change_password_rotates_sessions(client, register_user, auth_headers):
    user = register_user()
    old = user["token"]
    res = client.post(
        "/api/auth/change-password",
        json={"currentPassword": "password-123", "newPassword": "new-password-456"},
        headers=auth_headers(old),
    )
    assert res.status_code == 200
    new_token = res.json()["token"]
    assert new_token != old
    assert client.get("/api/items", headers=auth_headers(old)).status_code == 401
    assert client.get("/api/items", headers=auth_headers(new_token)).status_code == 200
    assert client.post("/api/auth/login", json={"email": user["user"]["email"], "password": "password-123"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": user["user"]["email"], "password": "new-password-456"}).status_code == 200

    wrong_current = client.post(
        "/api/auth/change-password",
        json={"currentPassword": "nope", "newPassword": "another-password"},
        headers=auth_headers(new_token),
    )
    assert wrong_current.status_code == 401


def test_register_seeds_no_workspace_content(client, register_user, auth_headers):
    user = register_user()
    h = auth_headers(user["token"])
    assert client.get("/api/items", headers=h).json() == []
    assert client.get("/api/agent/history", headers=h).json() == []  # scaffold:agent


def test_delete_account_removes_tenant_data(client, register_user, auth_headers):
    user = register_user()
    h = auth_headers(user["token"])
    client.post("/api/items", json={"title": "Temp"}, headers=h)
    client.post("/api/analytics/events", json={"events": [{"name": "pageview", "path": "/"}]}, headers=h)  # scaffold:analytics

    assert client.request("DELETE", "/api/auth/me", json={"password": "wrong"}, headers=h).status_code == 401
    res = client.request("DELETE", "/api/auth/me", json={"password": "password-123"}, headers=h)
    assert res.status_code == 200
    assert client.get("/api/auth/me", headers=h).json()["mode"] == "invalid"
    assert client.post("/api/auth/login", json={"email": user["user"]["email"], "password": "password-123"}).status_code == 401

    from app.repository import repo

    assert repo.list_global("items") == []
    assert all(e.get("userId") is None for e in repo.list_global("analytics_events"))  # scaffold:analytics
    assert all(s.get("userId") != user["user"]["id"] for s in repo.list_global("sessions"))


def test_delete_requires_session(client):
    res = client.request("DELETE", "/api/auth/me", json={"password": ""})
    assert res.status_code == 422


def test_max_users_caps_registration(client, monkeypatch):
    monkeypatch.setenv("STARTER_MAX_USERS", "1")
    first = client.post("/api/auth/register", json={"email": "one@example.com", "password": "password-123"})
    assert first.status_code == 201
    second = client.post("/api/auth/register", json={"email": "two@example.com", "password": "password-123"})
    assert second.status_code == 403
    assert client.post("/api/auth/login", json={"email": "one@example.com", "password": "password-123"}).status_code == 200


def test_expired_session_is_rejected_and_cleaned(client, register_user, auth_headers):
    user = register_user()
    from app.repository import repo

    for s in repo.list_global("sessions"):
        repo.update("sessions", s["id"], {"expiresAt": "2000-01-01T00:00:00+00:00"})
    assert client.get("/api/auth/me", headers=auth_headers(user["token"])).json()["mode"] == "invalid"
    assert repo.list_global("sessions") == []


def test_session_cookie_auth_register_me_logout(client, monkeypatch):
    from app.services.auth import session_cookie_name

    monkeypatch.setenv("STARTER_REQUIRE_AUTH", "1")

    res = client.post("/api/auth/register", json={"email": "cookie@example.com", "password": "password-123", "name": "Cookie"})
    assert res.status_code == 201
    set_cookie = res.headers.get("set-cookie", "")
    assert session_cookie_name() + "=" in set_cookie and "httponly" in set_cookie.lower() and "samesite=lax" in set_cookie.lower()
    assert client.cookies.get(session_cookie_name())

    me = client.get("/api/auth/me").json()
    assert me["authenticated"] is True and me["mode"] == "session" and me["user"]["email"] == "cookie@example.com"
    assert client.get("/api/items").status_code == 200

    # Logout clears the cookie and protected access.
    out = client.post("/api/auth/logout")
    assert out.status_code == 200 and "set-cookie" in out.headers
    assert not client.cookies.get(session_cookie_name())
    assert client.get("/api/items").status_code == 401


def test_oauth_dev_sets_session_cookie(client, monkeypatch):
    import urllib.parse
    from app.services.auth import session_cookie_name

    monkeypatch.setenv("STARTER_OAUTH_DEV", "1")
    start = client.get("/api/auth/oauth/google/start", follow_redirects=False)
    assert start.status_code == 302
    location = start.headers["location"]
    state = urllib.parse.parse_qs(urllib.parse.urlsplit(location).query)["state"][0]
    done = client.post("/api/auth/oauth/google/dev", data={"state": state, "email": "oauth-cookie@example.com"}, follow_redirects=False)
    assert done.status_code == 303
    assert "oauth_token=" in done.headers.get("location", "")
    assert session_cookie_name() + "=" in done.headers.get("set-cookie", "")
    me = client.get("/api/auth/me").json()
    assert me["authenticated"] is True and me["user"]["email"] == "oauth-cookie@example.com"
