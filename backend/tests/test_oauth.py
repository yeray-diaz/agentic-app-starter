"""OAuth sign-in: Google/Apple config, dev mode, account linking + pre-hijack guard."""

from __future__ import annotations

import urllib.parse

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.repository import repo
from app.services import oauth
from app.services.oauth import OAuthError

GOOGLE_ENV = {
    "STARTER_GOOGLE_CLIENT_ID": "test-google-client-id.apps.googleusercontent.com",
    "STARTER_GOOGLE_CLIENT_SECRET": "test-google-client-secret",
}


def _state_from(url: str) -> str:
    return urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["state"][0]


def test_providers_unconfigured_without_credentials(client):
    body = client.get("/api/auth/providers").json()
    assert body["devMode"] is False
    assert {p["id"]: p["enabled"] for p in body["providers"]} == {"google": False, "apple": False}


def test_dev_oauth_simulates_sign_in_end_to_end(client, monkeypatch):
    monkeypatch.setenv("STARTER_OAUTH_DEV", "1")
    providers = client.get("/api/auth/providers").json()
    assert providers["devMode"] is True
    assert all(p["dev"] is True and p["enabled"] is True for p in providers["providers"])

    start = client.get("/api/auth/oauth/google/start", follow_redirects=False)
    assert start.status_code == 302
    location = start.headers["location"]
    assert location.startswith("/api/auth/oauth/google/dev?state=")
    state = _state_from("http://x" + location)

    page = client.get(location)
    assert page.status_code == 200
    assert "Dev OAuth mode" in page.text and "Simulated identity provider" in page.text
    assert "STARTER_OAUTH_DEV=1" in page.text

    done = client.post(
        "/api/auth/oauth/google/dev",
        data={"state": state, "email": "dev.user@example.com", "name": "Dev User", "timezone": "Europe/Madrid"},
        follow_redirects=False,
    )
    assert done.status_code == 303
    target = done.headers["location"]
    assert target.startswith("http://testserver/login#oauth_token=")
    token = urllib.parse.unquote(target.split("#oauth_token=", 1)[1])

    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert me["authenticated"] is True and me["mode"] == "session"
    assert me["user"]["email"] == "dev.user@example.com"
    assert me["user"]["providers"] == ["google"] and me["user"]["hasPassword"] is False

    # State is single-use.
    replay = client.get(f"/api/auth/oauth/google/dev?state={state}", follow_redirects=False)
    assert replay.status_code == 400


def test_dev_oauth_cancel_and_invalid_state(client, monkeypatch):
    monkeypatch.setenv("STARTER_OAUTH_DEV", "1")
    start = client.get("/api/auth/oauth/apple/start", follow_redirects=False)
    state = _state_from("http://x" + start.headers["location"])
    cancel = client.get(f"/api/auth/oauth/apple/dev/cancel?state={state}", follow_redirects=False)
    assert cancel.status_code == 303 and "oauth_error=cancelled" in cancel.headers["location"]

    bad = client.get("/api/auth/oauth/google/callback?code=x&state=nope", follow_redirects=False)
    assert bad.status_code == 303 and "oauth_error=invalid_state" in bad.headers["location"]

    err = client.get("/api/auth/oauth/google/dev?state=nope")
    assert err.status_code == 400 and "Sign-in link expired" in err.text


def test_dev_mode_is_disabled_when_real_credentials_exist(client, monkeypatch):
    monkeypatch.setenv("STARTER_OAUTH_DEV", "1")
    for k, v in GOOGLE_ENV.items():
        monkeypatch.setenv(k, v)
    providers = {p["id"]: p for p in client.get("/api/auth/providers").json()["providers"]}
    assert providers["google"]["configured"] is True and providers["google"]["dev"] is False
    assert providers["apple"]["dev"] is True


def test_google_sign_in_url_and_callback(client, monkeypatch):
    for k, v in GOOGLE_ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("STARTER_APP_URL", "https://app.example.com")

    start = client.get("/api/auth/oauth/google/start", follow_redirects=False)
    assert start.status_code == 302
    location = start.headers["location"]
    assert location.startswith(oauth.GOOGLE_AUTH + "?")
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(location).query)
    assert q["client_id"] == [GOOGLE_ENV["STARTER_GOOGLE_CLIENT_ID"]]
    assert q["redirect_uri"] == ["http://testserver/api/auth/oauth/google/callback"]
    assert q["scope"] == ["openid email profile"]
    state = q["state"][0]

    monkeypatch.setattr(oauth, "_google_profile", lambda cfg, code, redirect_uri: {"subject": "g-123", "email": "G.User@Example.com", "verified": True, "name": "G User"})
    cb = client.get(f"/api/auth/oauth/google/callback?code=abc&state={state}", follow_redirects=False)
    assert cb.status_code == 303
    target = cb.headers["location"]
    assert target.startswith("https://app.example.com/login#oauth_token=")
    token = urllib.parse.unquote(target.split("#oauth_token=", 1)[1])
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert me["user"]["email"] == "g.user@example.com" and me["user"]["providers"] == ["google"]
    # New OAuth accounts are created with a tenant-scoped settings row.
    with __import__("app.tenancy", fromlist=["run_as"]).run_as(me["user"]["id"]):
        rows = repo.list("settings")
        assert len(rows) == 1 and rows[0]["name"] == "G User"


def test_google_callback_provider_error_cancels(client, monkeypatch):
    for k, v in GOOGLE_ENV.items():
        monkeypatch.setenv(k, v)
    start = client.get("/api/auth/oauth/google/start", follow_redirects=False)
    state = _state_from(start.headers["location"])
    cb = client.get(f"/api/auth/oauth/google/callback?state={state}&error=access_denied", follow_redirects=False)
    assert cb.status_code == 303 and "oauth_error=cancelled" in cb.headers["location"]


def test_apple_form_post_callback(client, monkeypatch):
    monkeypatch.setattr(oauth, "_config", lambda provider: {"client_id": "com.example.starter.web", "team_id": "TEAM", "key_id": "KEY", "private_key": "fake", "redirect_uri": ""} if provider == "apple" else None)
    start = client.get("/api/auth/oauth/apple/start", follow_redirects=False)
    location = start.headers["location"]
    assert location.startswith(oauth.APPLE_AUTH + "?")
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(location).query)
    assert q["response_mode"] == ["form_post"] and q["nonce"][0] and q["scope"] == ["name email"]

    monkeypatch.setattr(oauth, "_apple_profile", lambda cfg, code, redirect_uri, nonce, user_json=None: {"subject": "a-1", "email": "apple.user@example.com", "verified": True, "name": oauth._apple_user_name(user_json)})
    cb = client.post(
        "/api/auth/oauth/apple/callback",
        data={"code": "abc", "state": q["state"][0], "user": '{"name": {"firstName": "Ada", "lastName": "Lovelace"}}'},
        follow_redirects=False,
    )
    assert cb.status_code == 303 and "#oauth_token=" in cb.headers["location"]
    token = urllib.parse.unquote(cb.headers["location"].split("#oauth_token=", 1)[1])
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert me["user"]["name"] == "Ada Lovelace" and me["user"]["providers"] == ["apple"]


def test_pre_hijack_guard_refuses_linking_into_password_account(client, register_user):
    register_user(email="victim@example.com", password="attacker-chosen-password")
    with pytest.raises(OAuthError) as exc:
        oauth.login_or_register("google", "attacker-sub", "victim@example.com", True, name="Attacker", repo=repo)
    assert exc.value.code == "account_exists"
    with pytest.raises(OAuthError) as exc:
        oauth.login_or_register("apple", "attacker-apple-sub", "victim@example.com", True, repo=repo)
    assert exc.value.code == "account_exists"
    # Nothing was linked to the password account.
    victim = next(u for u in repo.list_global("users") if u["email"] == "victim@example.com")
    assert not victim.get("oauth")


def test_oauth_created_accounts_link_by_verified_email():
    first = oauth.login_or_register("google", "g-1", "person@example.com", True, name="Person", repo=repo)
    assert first["user"]["providers"] == ["google"]
    linked = oauth.login_or_register("apple", "a-1", "person@example.com", True, repo=repo)
    assert linked["user"]["id"] == first["user"]["id"]
    assert linked["user"]["providers"] == ["apple", "google"]
    # Already-linked subject signs in even when the provider stops sharing an email.
    again = oauth.login_or_register("google", "g-1", "", False, repo=repo)
    assert again["user"]["id"] == first["user"]["id"]


def test_oauth_rejects_unverified_missing_email_and_closed_registration(monkeypatch):
    monkeypatch.setenv("STARTER_MAX_USERS", "0")
    with pytest.raises(OAuthError) as exc:
        oauth.login_or_register("google", "sub", "new@example.com", True, repo=repo)
    assert exc.value.code == "registration_closed"

    monkeypatch.delenv("STARTER_MAX_USERS")
    with pytest.raises(OAuthError) as exc:
        oauth.login_or_register("google", "sub", "new@example.com", False, repo=repo)
    assert exc.value.code == "unverified"
    with pytest.raises(OAuthError) as exc:
        oauth.login_or_register("google", "sub", "", True, repo=repo)
    assert exc.value.code == "no_email"
    with pytest.raises(OAuthError) as exc:
        oauth.login_or_register("github", "sub", "new@example.com", True, repo=repo)
    assert exc.value.code == "failed"


# scaffold:calendar:start
def test_calendar_connect_url_uses_google_client_and_marks_intent(client, monkeypatch, register_user):
    user = register_user()
    h = {"Authorization": f"Bearer {user['token']}"}
    # Not configured → 400 with a friendly message.
    assert client.post("/api/calendar/google/connect-url", headers=h).status_code == 400

    for k, v in GOOGLE_ENV.items():
        monkeypatch.setenv(k, v)
    res = client.post("/api/calendar/google/connect-url", headers=h)
    assert res.status_code == 200
    url = res.json()["url"]
    assert url.startswith(oauth.GOOGLE_AUTH + "?")
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    assert q["scope"] == [oauth.CALENDAR_SCOPE] and q["access_type"] == ["offline"] and q["prompt"] == ["consent"]
    state = q["state"][0]
    assert oauth.state_intent(state, repo=repo) == "calendar"
    row = next(r for r in repo.list_global("oauth_states") if r["state"] == state)
    assert row["userId"] == user["user"]["id"] and row["intent"] == "calendar"


def test_calendar_requires_signed_in_account(client, monkeypatch):
    for k, v in GOOGLE_ENV.items():
        monkeypatch.setenv(k, v)
    res = client.post("/api/calendar/google/connect-url")
    assert res.status_code == 400
    assert "Sign in" in res.json()["detail"]
# scaffold:calendar:end


def test_dev_oauth_refuses_to_start_with_auth_required(monkeypatch):
    monkeypatch.setenv("STARTER_OAUTH_DEV", "1")
    monkeypatch.setenv("STARTER_REQUIRE_AUTH", "1")
    app = create_app()
    with pytest.raises(RuntimeError, match="STARTER_OAUTH_DEV"):
        with TestClient(app):
            pass


def test_apple_client_secret_is_es256_jwt(monkeypatch):
    import jwt
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives import serialization

    key = ec.generate_private_key(ec.SECP256R1())
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    secret = oauth._apple_client_secret({"team_id": "TEAM123456", "client_id": "com.example.web", "key_id": "KEY1234567", "private_key": pem})
    header = jwt.get_unverified_header(secret)
    claims = jwt.decode(secret, key.public_key(), algorithms=["ES256"], audience=oauth.APPLE_ISSUER)
    assert header["kid"] == "KEY1234567" and header["alg"] == "ES256"
    assert claims["iss"] == "TEAM123456" and claims["sub"] == "com.example.web" and claims["exp"] - claims["iat"] == 300


def test_apple_user_name_parsing():
    assert oauth._apple_user_name('{"name": {"firstName": "Ada", "lastName": "Lovelace"}}') == "Ada Lovelace"
    assert oauth._apple_user_name(None) == ""
    assert oauth._apple_user_name("not json") == ""
