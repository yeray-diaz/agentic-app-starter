"""Secure token encryption helper + Google Calendar read-only connection plumbing."""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from cryptography.fernet import Fernet

from app.clock import clock
from app.repository import repo
from app.services import crypto, google_calendar as gcal
from app.tenancy import run_as

RAW_EVENTS = {
    "items": [
        {"id": "e1", "summary": "Design review", "start": {"dateTime": "2026-12-28T10:00:00Z"}, "end": {"dateTime": "2026-12-28T11:00:00Z"}},
        {"id": "e2", "summary": "All-day offsite", "start": {"date": "2026-12-29"}, "end": {"date": "2026-12-30"}},
        {"id": "e3", "summary": "Cancelled", "status": "cancelled", "start": {"dateTime": "2026-12-28T12:00:00Z"}},
        {"id": "e4", "summary": "", "start": {"dateTime": "2026-12-28T14:30:00Z"}, "end": {"dateTime": "2026-12-28T15:00:00Z"}},
        {"id": "e5", "start": {"dateTime": "not-a-date"}},
        {"id": "e6", "summary": "No start"},
    ]
}


@pytest.fixture
def crypto_env(monkeypatch):
    monkeypatch.setenv("STARTER_TOKEN_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("STARTER_GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setenv("STARTER_GOOGLE_CLIENT_SECRET", "test-google-client-secret")


# ---------------------------------------------------------------- crypto helper


def test_token_crypto_roundtrip_and_tamper_detection(crypto_env):
    assert crypto.configured() is True
    enc = crypto.encrypt_token("refresh-token-value")
    assert enc != "refresh-token-value" and "refresh-token-value" not in enc
    assert crypto.decrypt_token(enc) == "refresh-token-value"

    with pytest.raises(crypto.TokenCryptoError):
        crypto.decrypt_token("not-a-valid-token")

    # A different key cannot decrypt.
    import os

    os.environ["STARTER_TOKEN_KEY"] = Fernet.generate_key().decode()
    with pytest.raises(crypto.TokenCryptoError):
        crypto.decrypt_token(enc)


def test_token_crypto_falls_back_to_derived_key(monkeypatch):
    monkeypatch.setenv("STARTER_GOOGLE_CLIENT_SECRET", "fallback-secret")
    assert crypto.configured() is True
    enc = crypto.encrypt_token("v")
    assert crypto.decrypt_token(enc) == "v"
    # A different fallback secret derives a different key.
    monkeypatch.setenv("STARTER_GOOGLE_CLIENT_SECRET", "other-secret")
    with pytest.raises(crypto.TokenCryptoError):
        crypto.decrypt_token(enc)


def test_token_crypto_unavailable_and_invalid_key(monkeypatch):
    assert crypto.configured() is False
    with pytest.raises(crypto.TokenCryptoUnavailable):
        crypto.encrypt_token("x")
    monkeypatch.setenv("STARTER_TOKEN_KEY", "not-a-fernet-key")
    with pytest.raises(crypto.TokenCryptoUnavailable):
        crypto.encrypt_token("x")


# ---------------------------------------------------------------- normalisation


def test_normalize_events_filters_and_sorts():
    out = gcal._normalize_events(RAW_EVENTS["items"], ZoneInfo("UTC"))
    # Sorted by date, then all-day before timed, then start time.
    assert [e["id"] for e in out] == ["e1", "e4", "e2"]
    assert out[0] == {"id": "e1", "title": "Design review", "date": "2026-12-28", "start": "10:00", "end": "11:00", "allDay": False}
    assert out[1] == {"id": "e4", "title": "(No title)", "date": "2026-12-28", "start": "14:30", "end": "15:00", "allDay": False}
    assert out[2] == {"id": "e2", "title": "All-day offsite", "date": "2026-12-29", "start": "", "end": "", "allDay": True}


# ---------------------------------------------------------------- storage / sync


def test_store_tokens_sync_status_and_disconnect(client, register_user, crypto_env, monkeypatch):
    user = register_user(timezone="UTC")
    uid = user["user"]["id"]
    h = {"Authorization": f"Bearer {user['token']}"}
    clock.freeze(datetime(2026, 12, 28, 8, 0, tzinfo=timezone.utc))

    calls: dict = {}

    def fake_fetch(access_token, time_min, time_max):
        calls.update(token=access_token, time_min=time_min, time_max=time_max)
        return RAW_EVENTS

    revoked: list[str] = []
    monkeypatch.setattr(gcal, "_fetch_raw_events", fake_fetch)
    monkeypatch.setattr(gcal, "_revoke_token", lambda token: revoked.append(token))

    with run_as(uid):
        row = gcal.store_tokens(uid, {"access_token": "access-1", "refresh_token": "refresh-1", "expires_in": 3600, "scope": "calendar.readonly"})
        assert row["provider"] == "google" and row["connectedAt"]
        # Tokens are encrypted at rest, never stored in plaintext.
        assert row["refreshTokenEnc"] != "refresh-1" and "refresh-1" not in str(row)
        assert row["accessTokenEnc"] != "access-1" and crypto.decrypt_token(row["refreshTokenEnc"]) == "refresh-1"
        assert calls == {"token": "access-1", "time_min": "2026-12-28T00:00:00Z", "time_max": "2027-01-04T00:00:00Z"}
        assert [e["id"] for e in row["events"]] == ["e1", "e4", "e2"]

        status = gcal.status(repo)
        assert status["configured"] is True and status["connected"] is True
        assert status["lastSyncedAt"] and status["syncError"] == ""
        assert [e["title"] for e in status["events"]] == ["Design review", "(No title)", "All-day offsite"]

        ctx = gcal.calendar_context(clock.now(repo), repo)
        assert ctx["connected"] is True and len(ctx["events"]) == 3

    # Status via API (tenant-scoped by the principal dependency).
    api_status = client.get("/api/calendar/status", headers=h).json()
    assert api_status["connected"] is True and len(api_status["events"]) == 3
    assert client.post("/api/calendar/sync", headers=h).status_code == 200

    with run_as(uid):
        after = gcal.disconnect(repo)
        assert after["connected"] is False and after["events"] == []
        assert revoked == ["refresh-1"]
        assert repo.list("calendar_accounts") == []

    # Other tenants never see the connection.
    other = register_user(email="other@example.com")
    assert client.get("/api/calendar/status", headers={"Authorization": f"Bearer {other['token']}"}).json()["connected"] is False


def test_store_tokens_requires_refresh_token(crypto_env):
    with run_as("u1"):
        with pytest.raises(gcal.CalendarError, match="refresh token"):
            gcal.store_tokens("u1", {"access_token": "access-only"})


def test_store_tokens_not_configured(monkeypatch):
    with pytest.raises(gcal.CalendarError, match="isn't configured"):
        gcal.store_tokens("u1", {"access_token": "a", "refresh_token": "r"})


def test_refresh_uses_refresh_token_and_persists_new_access_token(crypto_env, monkeypatch):
    clock.freeze(datetime(2026, 12, 28, 8, 0, tzinfo=timezone.utc))
    with run_as("u1"):
        repo.upsert_by(
            "calendar_accounts",
            {},
            {
                "provider": "google",
                "refreshTokenEnc": crypto.encrypt_token("refresh-old"),
                "accessTokenEnc": crypto.encrypt_token("access-expired"),
                "tokenExpiresAt": 0,
                "events": [],
            },
        )
        token_requests: list[dict] = []

        def fake_post(url, data):
            token_requests.append(data)
            return {"access_token": "access-new", "expires_in": 3600}

        monkeypatch.setattr(gcal, "_post_form", fake_post)
        monkeypatch.setattr(gcal, "_fetch_raw_events", lambda token, time_min, time_max: {"items": []})
        gcal.sync_events(repo)
        assert token_requests[0]["refresh_token"] == "refresh-old" and token_requests[0]["grant_type"] == "refresh_token"
        row = repo.list("calendar_accounts")[0]
        assert crypto.decrypt_token(row["accessTokenEnc"]) == "access-new"
        assert row["tokenExpiresAt"] > 0


def test_auth_error_drops_connection_and_sync_error_is_cached(crypto_env, monkeypatch):
    clock.freeze(datetime(2026, 12, 28, 8, 0, tzinfo=timezone.utc))
    with run_as("u1"):
        repo.upsert_by(
            "calendar_accounts",
            {},
            {"provider": "google", "refreshTokenEnc": crypto.encrypt_token("r"), "accessTokenEnc": crypto.encrypt_token("a"), "tokenExpiresAt": 9e12, "events": []},
        )
        monkeypatch.setattr(gcal, "_fetch_raw_events", lambda *a, **k: (_ for _ in ()).throw(gcal.CalendarAuthError("revoked")))
        with pytest.raises(gcal.CalendarAuthError):
            gcal.sync_events(repo)
        assert repo.list("calendar_accounts") == []  # connection dropped so the UI asks to reconnect

        repo.upsert_by(
            "calendar_accounts",
            {},
            {"provider": "google", "refreshTokenEnc": crypto.encrypt_token("r"), "accessTokenEnc": crypto.encrypt_token("a"), "tokenExpiresAt": 9e12, "events": []},
        )
        monkeypatch.setattr(gcal, "_fetch_raw_events", lambda *a, **k: (_ for _ in ()).throw(gcal.CalendarError("API disabled")))
        with pytest.raises(gcal.CalendarError, match="API disabled"):
            gcal.sync_events(repo)
        row = repo.list("calendar_accounts")[0]
        assert row["syncError"] == "API disabled"
        assert gcal.status(repo, auto_sync=False)["syncError"] == "API disabled"


def test_calendar_routes_unconfigured_and_errors(client, register_user, auth_headers, monkeypatch):
    user = register_user()
    h = auth_headers(user["token"])
    status = client.get("/api/calendar/status", headers=h).json()
    assert status == {"provider": "google", "configured": False, "connected": False, "lastSyncedAt": None, "events": [], "syncError": ""}
    sync = client.post("/api/calendar/sync", headers=h)
    assert sync.status_code == 400 and "Connect Google Calendar first" in sync.json()["detail"]
    assert client.post("/api/calendar/disconnect", headers=h).status_code == 200

    monkeypatch.setenv("STARTER_GOOGLE_CLIENT_ID", "cid")
    monkeypatch.setenv("STARTER_GOOGLE_CLIENT_SECRET", "csecret")
    assert client.get("/api/calendar/status", headers=h).json()["configured"] is True
    url = client.post("/api/calendar/google/connect-url", headers=h).json()["url"]
    assert "accounts.google.com" in url and "calendar.readonly" in url
