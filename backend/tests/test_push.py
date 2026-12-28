"""Web Push reminders: prefs, subscriptions, delivery stub, scheduler and API routes."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.clock import clock
from app.repository import repo
from app.services import reminders
from app.tenancy import run_as

VAPID_ENV = {
    "STARTER_VAPID_PUBLIC_KEY": "test-public-key",
    "STARTER_VAPID_PRIVATE_KEY": "test-private-key",
    "STARTER_VAPID_SUBJECT": "mailto:you@example.com",
}
SUB = {"endpoint": "https://push.example.com/sub/1", "keys": {"p256dh": "p256dh-key", "auth": "auth-key"}}


@pytest.fixture
def vapid(monkeypatch):
    for k, v in VAPID_ENV.items():
        monkeypatch.setenv(k, v)


def test_push_config_and_validation(vapid):
    cfg = reminders.push_config()
    assert cfg["configured"] is True and cfg["publicKey"] == "test-public-key"
    assert reminders.validate_time("09:00") == "09:00"
    for bad in ("9:00", "24:00", "09:60", "noon"):
        with pytest.raises(ValueError):
            reminders.validate_time(bad)
    with pytest.raises(ValueError):
        reminders._clean_subscription({"endpoint": "http://insecure.example.com/x", "keys": {"p256dh": "a", "auth": "b"}})
    with pytest.raises(ValueError):
        reminders._clean_subscription({"endpoint": "https://push.example.com/x", "keys": {"p256dh": "a"}})


def test_prefs_require_vapid_to_enable():
    with pytest.raises(ValueError, match="not configured"):
        reminders.save_prefs(repo, enabled=True, time="09:00")
    prefs = reminders.save_prefs(repo, enabled=False, time="10:30")
    assert prefs["enabled"] is False and prefs["time"] == "10:30" and prefs["timezone"] == "UTC"


def test_subscriptions_are_upserted_and_removed(vapid):
    assert reminders.add_subscription(repo, SUB, "TestBrowser/1.0") == 1
    assert reminders.add_subscription(repo, {**SUB, "keys": {"p256dh": "new", "auth": "new"}}) == 1
    assert reminders.subscriptions(repo)[0]["keys"]["p256dh"] == "new"
    assert reminders.remove_subscription(repo, SUB["endpoint"]) == 0


def test_send_test_uses_deliver_and_removes_gone_endpoints(vapid, monkeypatch):
    reminders.add_subscription(repo, SUB)
    monkeypatch.setattr(reminders, "deliver", lambda sub, payload, cfg=None: {"ok": True, "remove": False})
    assert reminders.send_test(repo) == {"sent": 1, "failed": 0, "removed": 0}

    reminders.remove_subscription(repo, SUB["endpoint"])
    with pytest.raises(ValueError, match="No browser subscribed"):
        reminders.send_test(repo)
    reminders.add_subscription(repo, SUB)
    monkeypatch.setattr(reminders, "deliver", lambda sub, payload, cfg=None: {"ok": False, "remove": True, "status": 410})
    assert reminders.send_test(repo) == {"sent": 0, "failed": 1, "removed": 1}


def test_deliver_handles_webpush_errors(monkeypatch, vapid):
    import pywebpush

    class Gone(Exception):
        response = type("R", (), {"status_code": 410})()

    def boom(**_kwargs):
        raise Gone("gone")

    monkeypatch.setattr(pywebpush, "webpush", boom)
    res = reminders.deliver(SUB, {"title": "x"})
    assert res["ok"] is False and res["remove"] is True and res["status"] == 410

    monkeypatch.setattr(pywebpush, "webpush", lambda **kwargs: None)
    assert reminders.deliver(SUB, {"title": "x"}) == {"ok": True, "remove": False}
    assert reminders.deliver(SUB, {"title": "x"}, cfg={"configured": False})["error"] == "not-configured"


def test_run_due_reminders_once_per_local_day(client, register_user, vapid, monkeypatch):
    user = register_user(timezone="UTC")
    uid = user["user"]["id"]
    clock.freeze(datetime(2026, 12, 28, 9, 30, tzinfo=timezone.utc))
    with run_as(uid):
        reminders.save_prefs(repo, enabled=True, time="09:00")
        reminders.add_subscription(repo, SUB)
        from app.clock import clock as clk
        from app.models import ItemIn
        from app.services.items import ItemUseCases

        ItemUseCases(repo, clk).create(ItemIn(title="Due today", dueDate="2026-12-28"))
        ItemUseCases(repo, clk).create(ItemIn(title="Done", dueDate="2026-12-28", status="done"))

    sent: list[dict] = []
    monkeypatch.setattr(reminders, "deliver", lambda sub, payload, cfg=None: sent.append(payload) or {"ok": True, "remove": False})

    # Before the chosen time → nothing.
    early = reminders.run_due_reminders(datetime(2026, 12, 28, 8, 0, tzinfo=timezone.utc), repo)
    assert early["sent"] == 0 and sent == []

    stats = reminders.run_due_reminders(datetime(2026, 12, 28, 9, 30, tzinfo=timezone.utc), repo)
    assert stats == {"users": 1, "reminded": 1, "sent": 1, "failed": 0, "removed": 0}
    assert len(sent) == 1
    assert sent[0]["title"] == "Open items waiting" and "1 open item" in sent[0]["body"]
    assert sent[0]["tag"] == "daily-items:2026-12-28" and sent[0]["url"] == "/"

    again = reminders.run_due_reminders(datetime(2026, 12, 28, 10, 0, tzinfo=timezone.utc), repo)
    assert again["reminded"] == 0 and again["sent"] == 0 and len(sent) == 1

    with run_as(uid):
        prefs = reminders.get_prefs(repo)
        assert prefs["lastSentDate"] == "2026-12-28" and prefs["lastSentAt"]


def test_run_due_reminders_skips_when_nothing_is_pending(client, register_user, vapid, monkeypatch):
    user = register_user(timezone="UTC")
    uid = user["user"]["id"]
    with run_as(uid):
        reminders.save_prefs(repo, enabled=True, time="09:00")
        reminders.add_subscription(repo, SUB)
    called: list[dict] = []
    monkeypatch.setattr(reminders, "deliver", lambda sub, payload, cfg=None: called.append(payload) or {"ok": True, "remove": False})
    stats = reminders.run_due_reminders(datetime(2026, 12, 28, 9, 30, tzinfo=timezone.utc), repo)
    assert stats["reminded"] == 0 and called == []
    # Disabled prefs are skipped before any items check.
    with run_as(uid):
        reminders.save_prefs(repo, enabled=False, time="09:00")
    assert reminders.run_due_reminders(datetime(2026, 12, 28, 9, 30, tzinfo=timezone.utc), repo)["users"] == 0


def test_run_due_reminders_without_vapid_is_noop():
    assert reminders.run_due_reminders(datetime(2026, 12, 28, 9, 30, tzinfo=timezone.utc), repo)["sent"] == 0
    assert reminders.loop_enabled() is False


def test_push_routes(client, register_user, auth_headers, vapid, monkeypatch):
    user = register_user(timezone="Europe/Madrid")
    h = auth_headers(user["token"])

    prefs = client.get("/api/push/prefs", headers=h).json()
    assert prefs == {"configured": True, "publicKey": "test-public-key", "enabled": False, "time": "09:00", "timezone": "Europe/Madrid", "subscriptions": 0}

    assert client.put("/api/push/prefs", json={"enabled": True, "time": "25:00"}, headers=h).status_code == 400
    enabled = client.put("/api/push/prefs", json={"enabled": True, "time": "18:15"}, headers=h)
    assert enabled.status_code == 200 and enabled.json()["enabled"] is True and enabled.json()["time"] == "18:15"

    bad = client.post("/api/push/subscriptions", json={"endpoint": "http://bad", "keys": {"p256dh": "a", "auth": "b"}}, headers=h)
    assert bad.status_code == 400
    added = client.post("/api/push/subscriptions", json=SUB, headers=h)
    assert added.status_code == 200 and added.json() == {"ok": True, "subscriptions": 1}

    monkeypatch.setattr(reminders, "deliver", lambda sub, payload, cfg=None: {"ok": True, "remove": False})
    test = client.post("/api/push/test", headers=h)
    assert test.status_code == 200 and test.json()["sent"] == 1 and test.json()["ok"] is True

    removed = client.request("DELETE", "/api/push/subscriptions", json={"endpoint": SUB["endpoint"]}, headers=h)
    assert removed.status_code == 200 and removed.json()["subscriptions"] == 0
    no_subs = client.post("/api/push/test", headers=h)
    assert no_subs.status_code == 400 and "No browser subscribed" in no_subs.json()["detail"]


def test_push_routes_report_unconfigured(client, register_user, auth_headers):
    h = auth_headers(register_user()["token"])
    prefs = client.get("/api/push/prefs", headers=h).json()
    assert prefs["configured"] is False and prefs["publicKey"] is None
    res = client.put("/api/push/prefs", json={"enabled": True, "time": "09:00"}, headers=h)
    assert res.status_code == 400 and "VAPID" in res.json()["detail"]
