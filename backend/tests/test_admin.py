"""Owner-only admin console APIs."""

from __future__ import annotations


def test_admin_console_is_disabled_by_default(client, register_user, auth_headers):
    user = register_user(email="owner@example.com")
    assert client.get("/api/admin/overview", headers=auth_headers(user["token"])).status_code == 403
    # Local workspace / service tokens never qualify.
    assert client.get("/api/admin/overview").status_code == 403


def test_admin_allowlist_enforces_owner_only(client, monkeypatch, register_user, auth_headers):
    monkeypatch.setenv("STARTER_ADMIN_EMAILS", "Owner@Example.com, second@example.com")
    owner = register_user(email="owner@example.com", name="Owner")
    other = register_user(email="other@example.com", name="Other")
    ho, hx = auth_headers(owner["token"]), auth_headers(other["token"])

    assert client.get("/api/admin/overview", headers=hx).status_code == 403
    assert client.get("/api/admin/overview").status_code == 403

    client.post("/api/items", json={"title": "Owner item"}, headers=ho)
    client.post("/api/analytics/events", json={"events": [{"name": "pageview", "path": "/", "visitorId": "v1"}]}, headers=ho)  # scaffold:analytics

    overview = client.get("/api/admin/overview", headers=ho)
    assert overview.status_code == 200
    ov = overview.json()
    assert ov["storage"] in ("json", "mongo") and ov["schemaVersion"] >= 1 and ov["authRequired"] is False
    assert ov["counts"]["users"] == 2 and ov["counts"]["items"] == 1
    assert ov["counts"]["analytics_events"] == 1  # scaffold:analytics

    users = client.get("/api/admin/users", headers=ho).json()
    assert users["total"] == 2
    owner_row = next(u for u in users["users"] if u["email"] == "owner@example.com")
    assert owner_row["items"] == 1 and owner_row["sessions"] >= 1 and owner_row["hasPassword"] is True
    assert "passwordHash" not in owner_row and "tokenHash" not in str(users)

    events = client.get("/api/admin/events", headers=ho).json()
    assert events["total"] >= 1 and "ItemCreated" in events["types"]
    assert events["events"][0]["userEmail"] == "owner@example.com"
    assert client.get("/api/admin/events?type=ItemCreated", headers=ho).json()["total"] == 1
    assert client.get("/api/admin/events?type=Nope", headers=ho).json()["total"] == 0

    # scaffold:analytics:start
    analytics = client.get("/api/admin/analytics?days=7", headers=ho).json()
    assert analytics["totals"]["pageviews"] == 1 and analytics["totals"]["visitors"] == 1
    # scaffold:analytics:end

    calls = client.get("/api/admin/tool-calls", headers=ho).json()  # scaffold:agent
    assert calls["total"] == 0 and calls["calls"] == []  # scaffold:agent
    assert client.get("/api/admin/events?limit=0", headers=ho).status_code == 422


# scaffold:agent:start
def test_admin_tool_calls_view(client, monkeypatch, register_user, auth_headers):
    monkeypatch.setenv("STARTER_ADMIN_EMAILS", "owner@example.com")
    owner = register_user(email="owner@example.com")
    ho = auth_headers(owner["token"])
    from app.services.agent.tools import run_tool
    from app.tenancy import run_as

    with run_as(owner["user"]["id"]):
        run_tool("create_item", {"title": "Via tool"})
        run_tool("does_not_exist", {})

    calls = client.get("/api/admin/tool-calls", headers=ho).json()
    assert calls["total"] == 2
    assert {c["tool"] for c in calls["calls"]} == {"create_item", "does_not_exist"}
    failed = client.get("/api/admin/tool-calls?tool=does_not_exist", headers=ho).json()
    assert failed["total"] == 1 and failed["calls"][0]["ok"] is False
# scaffold:agent:end
