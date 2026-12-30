"""Shared email sender + daily digest preferences, rendering and scheduling."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.clock import clock
from app.repository import repo
from app.services import digest, email as email_service
from app.tenancy import run_as


@pytest.fixture(autouse=True)
def _email_env(monkeypatch):
    for key in (
        "STARTER_EMAIL_PROVIDER",
        "STARTER_EMAIL_FROM",
        "STARTER_SMTP_HOST",
        "STARTER_SMTP_PORT",
        "STARTER_SMTP_USER",
        "STARTER_SMTP_PASSWORD",
        "STARTER_DAILY_DIGEST_HOUR",
        "RESEND_API_KEY",
    ):
        monkeypatch.delenv(key, raising=False)


def test_console_provider_records_log_and_validates_recipient(client):
    with run_as("tenant-a"):
        ok = email_service.send_email("owner@example.com", "Hello", "<p>Hi</p>", "Hi", repo=repo)
        assert ok["ok"] is True and ok["provider"] == "console" and ok["to"] == "owner@example.com"
        bad = email_service.send_email("not-an-email", "Hello", "<p>Hi</p>", "Hi", repo=repo)
        assert bad["ok"] is False and "invalid recipient" in bad["error"]
        rows = repo.list("email_log")
        assert len(rows) == 2 and rows[0]["provider"] == "console"


def test_smtp_provider_sends_and_records_failures(monkeypatch):
    class FakeSMTP:
        sent = []

        def __init__(self, host, port, timeout=20):
            self.host, self.port = host, port

        def starttls(self, context=None):
            pass

        def login(self, user, password):
            self.logged = (user, password)

        def send_message(self, msg):
            FakeSMTP.sent.append(msg)

        def quit(self):
            pass

    monkeypatch.setenv("STARTER_EMAIL_PROVIDER", "smtp")
    monkeypatch.setenv("STARTER_SMTP_HOST", "smtp.example.test")
    monkeypatch.setenv("STARTER_EMAIL_FROM", "digest@example.com")
    monkeypatch.setattr("smtplib.SMTP", FakeSMTP)
    with run_as("tenant-smtp"):
        res = email_service.send_email("owner@example.com", "Digest", "<p>Body</p>", "Body", repo=repo)
        assert res["ok"] is True and res["provider"] == "smtp"
        assert FakeSMTP.sent[0]["To"] == "owner@example.com" and FakeSMTP.sent[0]["Subject"] == "Digest"

    class FailingSMTP(FakeSMTP):
        def send_message(self, msg):
            raise RuntimeError("smtp down")

    monkeypatch.setattr("smtplib.SMTP", FailingSMTP)
    with run_as("tenant-smtp"):
        failed = email_service.send_email("owner@example.com", "Digest", "<p>Body</p>", "Body", repo=repo)
        assert failed["ok"] is False and "smtp down" in failed["error"]


def test_resend_api_key_fallback_uses_resend_smtp(monkeypatch):
    class FakeSMTP:
        seen = []

        def __init__(self, host, port, timeout=20):
            FakeSMTP.seen.append(("host", host, port))

        def starttls(self, context=None):
            pass

        def login(self, user, password):
            FakeSMTP.seen.append(("login", user, password))

        def send_message(self, msg):
            FakeSMTP.seen.append(("sent", msg["To"]))

        def quit(self):
            pass

    monkeypatch.setenv("RESEND_API_KEY", "re_test_placeholder_key")
    monkeypatch.setenv("STARTER_EMAIL_PROVIDER", "smtp")
    monkeypatch.setenv("STARTER_EMAIL_FROM", "digest@example.com")
    monkeypatch.setattr("smtplib.SMTP", FakeSMTP)
    cfg = email_service.email_config()
    assert cfg["provider"] == "smtp" and cfg["host"] == "smtp.resend.com" and cfg["user"] == "resend" and cfg["password"] == "re_test_placeholder_key"
    with run_as("tenant-resend"):
        res = email_service.send_email("owner@example.com", "Digest", "<p>Body</p>", "Body", repo=repo)
        assert res["ok"] is True and res["provider"] == "smtp"
        assert ("host", "smtp.resend.com", 587) in FakeSMTP.seen
        assert ("login", "resend", "re_test_placeholder_key") in FakeSMTP.seen
        assert ("sent", "owner@example.com") in FakeSMTP.seen


def test_resend_provider_uses_http_api(monkeypatch):
    calls = []

    class FakeResp:
        status_code = 200
        content = b"{}"
        text = "{}"

        def json(self):
            return {"id": "re_email_123"}

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append((url, headers, json, timeout))
        return FakeResp()

    monkeypatch.setenv("RESEND_API_KEY", "re_test_placeholder_key")
    monkeypatch.setenv("STARTER_EMAIL_PROVIDER", "resend")
    monkeypatch.setenv("STARTER_EMAIL_FROM", "digest@example.com")
    monkeypatch.setattr(email_service.httpx, "post", fake_post)
    with run_as("tenant-resend-api"):
        res = email_service.send_email("owner@example.com", "Digest", "<p>Body</p>", "Body", repo=repo)
        assert res["ok"] is True and res["provider"] == "resend" and res["id"] == "re_email_123"
        assert calls and calls[0][0] == "https://api.resend.com/emails"
        assert calls[0][1]["Authorization"] == "Bearer re_test_placeholder_key"
        assert calls[0][2]["to"] == ["owner@example.com"] and calls[0][2]["from"] == "digest@example.com"


def test_render_digest_escapes_html_and_builds_text_and_links():
    digest_data = {
        "subject": "Today <plan>",
        "preheader": "Summary",
        "sections": [{"heading": "Due", "items": ["One <item>", {"text": "Open app", "href": "/today"}]}],
    }
    html, text = digest.render_digest(digest_data, app_name="Starter", app_url="https://app.example.test")
    assert "Today &lt;plan&gt;" in html and "One &lt;item&gt;" in html
    assert 'href="https://app.example.test/today"' in html
    assert "Due" in text and "One <item>" in text and "https://app.example.test/today" in text


def test_daily_digest_prefs_and_test_endpoint(client, register_user, auth_headers):
    user = register_user()
    h = auth_headers(user["token"])
    got = client.get("/api/email/prefs", headers=h)
    assert got.status_code == 200
    body = got.json()
    assert body["enabled"] is True and body["hour"] == 7 and body["to"] == user["user"]["email"]
    assert body["configured"] is True and body["provider"] == "console"
    saved = client.put("/api/email/prefs", json={"enabled": False, "hour": 9, "to": "other@example.com"}, headers=h)
    assert saved.status_code == 200
    assert saved.json()["enabled"] is False and saved.json()["hour"] == 9 and saved.json()["to"] == "other@example.com"
    test = client.post("/api/email/test", headers=h)
    assert test.status_code == 200 and test.json()["ok"] is True and test.json()["to"] == "other@example.com"


def test_run_daily_email_respects_hour_disabled_nonempty_and_runs_once(client, register_user):
    user = register_user(timezone="UTC")
    uid = user["user"]["id"]
    clock.freeze(datetime(2026, 12, 29, 7, 30, tzinfo=timezone.utc))
    try:
        with run_as(uid):
            digest.save_prefs(repo, {"enabled": True, "hour": 8, "to": ""})
            assert digest.run_daily_email(repo, clock, lambda r, c: None) is None  # before hour
            digest.save_prefs(repo, {"enabled": True, "hour": 7, "to": ""})
            assert digest.run_daily_email(repo, clock, lambda r, c: None) is None  # nothing to report, no run recorded
            assert repo.list("workflow_runs") == []
            built = digest.sample_digest("Starter")
            sent = digest.run_daily_email(repo, clock, lambda r, c: built, app_name="Starter")
            assert sent and sent["ok"] is True and sent["to"] == "user1@example.com"
            assert len([r for r in repo.list("workflow_runs") if str(r.get("key")).startswith("daily_email:")]) == 1
            assert digest.run_daily_email(repo, clock, lambda r, c: built, app_name="Starter") is None  # once per day
            digest.save_prefs(repo, {"enabled": False, "hour": 7, "to": ""})
            clock.freeze(datetime(2026, 12, 30, 7, 30, tzinfo=timezone.utc))
            assert digest.run_daily_email(repo, clock, lambda r, c: built, app_name="Starter") is None  # disabled
    finally:
        clock.reset()
