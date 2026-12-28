"""Settings and workspace maintenance (export / reset)."""

from __future__ import annotations


def test_settings_defaults_and_save(client):
    first = client.get("/api/settings").json()
    assert first["stored"] is False and first["onboarded"] is False
    assert first["timezone"] == "UTC" and first["name"] == ""

    saved = client.put("/api/settings", json={"name": "Local User", "timezone": "Europe/Madrid"})
    assert saved.status_code == 200
    body = saved.json()
    assert body["stored"] is True and body["onboarded"] is True
    assert body["name"] == "Local User" and body["timezone"] == "Europe/Madrid"

    again = client.get("/api/settings").json()
    assert again["name"] == "Local User" and again["timezone"] == "Europe/Madrid" and again["stored"] is True


def test_settings_validate_timezone(client):
    assert client.put("/api/settings", json={"name": "x", "timezone": "Not/AZone"}).status_code == 422
    assert client.put("/api/settings", json={"name": "x", "timezone": "Asia/Tokyo"}).status_code == 200


def test_export_excludes_credentials_and_runtime_state(client, register_user, auth_headers):
    user = register_user()
    h = auth_headers(user["token"])
    client.post("/api/items", json={"title": "Exported"}, headers=h)
    client.put("/api/settings", json={"name": "Exporter", "timezone": "UTC"}, headers=h)
    client.post("/api/push/subscriptions", json={"endpoint": "https://push.example.com/sub/1", "keys": {"p256dh": "k", "auth": "a"}}, headers=h)  # scaffold:push

    export = client.get("/api/export", headers=h)
    assert export.status_code == 200
    data = export.json()
    assert data["schemaVersion"] >= 1 and data["exportedAt"]
    cols = data["collections"]
    assert [i["title"] for i in cols["items"]] == ["Exported"]
    assert cols["settings"][0]["name"] == "Exporter"
    for excluded in ("users", "sessions"):
        assert excluded not in cols
    assert "oauth_states" not in cols  # scaffold:oauth
    assert "analytics_events" not in cols  # scaffold:analytics
    assert "push_subscriptions" not in cols  # scaffold:push
    assert "calendar_accounts" not in cols  # scaffold:calendar
    assert "agent_insights" not in cols and "agent_tool_calls" not in cols  # scaffold:agent
    serialized = export.text
    assert "passwordHash" not in serialized and "tokenHash" not in serialized and "Exported" in serialized


def test_reset_wipes_workspace_but_keeps_settings_and_device_prefs(client, register_user, auth_headers):
    user = register_user()
    h = auth_headers(user["token"])
    client.put("/api/settings", json={"name": "Keeper", "timezone": "UTC"}, headers=h)
    client.post("/api/items", json={"title": "One"}, headers=h)
    client.post("/api/items", json={"title": "Two"}, headers=h)
    client.post("/api/push/subscriptions", json={"endpoint": "https://push.example.com/sub/1", "keys": {"p256dh": "k", "auth": "a"}}, headers=h)  # scaffold:push
    assert len(client.get("/api/events", headers=h).json()) >= 2

    res = client.post("/api/reset", json={"keepSettings": True}, headers=h)
    assert res.status_code == 200 and res.json()["ok"] is True and res.json()["removed"] >= 2
    assert client.get("/api/items", headers=h).json() == []
    assert client.get("/api/events", headers=h).json() == []
    after = client.get("/api/settings", headers=h).json()
    assert after["name"] == "Keeper" and after["stored"] is True
    # scaffold:push:start
    # Device-level push subscriptions survive a workspace reset.
    from app.repository import repo

    assert len(repo.list_global("push_subscriptions")) == 1
    # scaffold:push:end

    # keepSettings=false also clears settings.
    wipe = client.post("/api/reset", json={"keepSettings": False}, headers=h)
    assert wipe.status_code == 200
    gone = client.get("/api/settings", headers=h).json()
    assert gone["stored"] is False and gone["onboarded"] is False


def test_reset_is_tenant_scoped(client, register_user, auth_headers):
    alice = register_user(email="alice@example.com")
    bob = register_user(email="bob@example.com")
    client.post("/api/items", json={"title": "Alice keeps this"}, headers=auth_headers(alice["token"]))
    client.post("/api/items", json={"title": "Bob wipes this"}, headers=auth_headers(bob["token"]))
    client.post("/api/reset", json={"keepSettings": True}, headers=auth_headers(bob["token"]))
    assert [i["title"] for i in client.get("/api/items", headers=auth_headers(alice["token"])).json()] == ["Alice keeps this"]
