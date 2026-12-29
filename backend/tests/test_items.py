"""Example domain CRUD + tenant isolation + domain event audit."""

from __future__ import annotations


def test_item_crud_lifecycle(client, register_user, auth_headers):
    user = register_user()
    h = auth_headers(user["token"])

    created = client.post("/api/items", json={"title": "  Write the docs  ", "notes": "README + SKILL", "dueDate": "2026-12-30", "priority": 1}, headers=h)
    assert created.status_code == 201
    item = created.json()
    assert item["id"] and item["title"] == "Write the docs" and item["status"] == "open"
    assert item["dueDate"] == "2026-12-30" and item["priority"] == 1 and item["completedAt"] is None

    fetched = client.get(f"/api/items/{item['id']}", headers=h)
    assert fetched.status_code == 200 and fetched.json()["title"] == "Write the docs"

    # Partial update: only provided fields change; completing stamps completedAt.
    updated = client.put(f"/api/items/{item['id']}", json={"status": "done"}, headers=h)
    assert updated.status_code == 200
    body = updated.json()
    assert body["status"] == "done" and body["completedAt"] is not None
    assert body["title"] == "Write the docs" and body["notes"] == "README + SKILL"

    reopened = client.put(f"/api/items/{item['id']}", json={"status": "open"}, headers=h)
    assert reopened.json()["completedAt"] is None

    # Filters + ordering (priority 1 before 2 before 3, then due date).
    client.post("/api/items", json={"title": "Low priority", "priority": 3}, headers=h)
    client.post("/api/items", json={"title": "Done already", "status": "done"}, headers=h)
    listed = client.get("/api/items", headers=h).json()
    assert [i["title"] for i in listed] == ["Write the docs", "Done already", "Low priority"]
    assert [i["title"] for i in client.get("/api/items?status=open", headers=h).json()] == ["Write the docs", "Low priority"]
    assert [i["title"] for i in client.get("/api/items?status=done", headers=h).json()] == ["Done already"]

    deleted = client.delete(f"/api/items/{item['id']}", headers=h)
    assert deleted.status_code == 200 and deleted.json() == {"ok": True}
    assert client.get(f"/api/items/{item['id']}", headers=h).status_code == 404
    assert client.delete(f"/api/items/{item['id']}", headers=h).status_code == 404


def test_item_validation(client, register_user, auth_headers):
    h = auth_headers(register_user()["token"])
    assert client.post("/api/items", json={"title": ""}, headers=h).status_code == 422
    assert client.post("/api/items", json={"title": "x", "priority": 9}, headers=h).status_code == 422
    assert client.post("/api/items", json={"title": "x", "status": "archived"}, headers=h).status_code == 422
    assert client.post("/api/items", json={"title": "x", "dueDate": "2026-13-40"}, headers=h).status_code == 422
    created = client.post("/api/items", json={"title": "x", "dueDate": ""}, headers=h)
    assert created.status_code == 201 and created.json()["dueDate"] is None
    item_id = created.json()["id"]
    assert client.put(f"/api/items/{item_id}", json={"title": "   "}, headers=h).status_code == 422


def test_items_are_tenant_scoped(client, register_user, auth_headers):
    alice = register_user(email="alice@example.com")
    bob = register_user(email="bob@example.com")
    ha, hb = auth_headers(alice["token"]), auth_headers(bob["token"])

    item = client.post("/api/items", json={"title": "Alice's item", "notes": "private"}, headers=ha).json()
    assert [i["title"] for i in client.get("/api/items", headers=ha).json()] == ["Alice's item"]
    assert client.get("/api/items", headers=hb).json() == []
    assert client.get(f"/api/items/{item['id']}", headers=hb).status_code == 404
    assert client.put(f"/api/items/{item['id']}", json={"title": "Hijacked"}, headers=hb).status_code == 404
    assert client.delete(f"/api/items/{item['id']}", headers=hb).status_code == 404
    # Original owner is unaffected.
    assert client.get(f"/api/items/{item['id']}", headers=ha).json()["title"] == "Alice's item"


def test_item_mutations_publish_domain_events(client, register_user, auth_headers):
    h = auth_headers(register_user()["token"])
    item = client.post("/api/items", json={"title": "Tracked"}, headers=h).json()
    client.put(f"/api/items/{item['id']}", json={"status": "done"}, headers=h)
    client.delete(f"/api/items/{item['id']}", headers=h)

    events = client.get("/api/events", headers=h).json()
    types = [e["type"] for e in events]
    assert types == ["ItemDeleted", "ItemCompleted", "ItemCreated"]
    assert events[-1]["payload"]["itemId"] == item["id"]
    assert events[-1]["actor"] == "session" and events[-1]["requestId"]
    assert all(e["type"] != "ItemCreated" or "title" not in e["payload"] for e in events)

    filtered = client.get("/api/events?type=ItemDeleted", headers=h).json()
    assert [e["type"] for e in filtered] == ["ItemDeleted"]
    # Local workspace (no Authorization header, no session cookie) sees none of Alice's events.
    client.cookies.clear()
    assert client.get("/api/events").json() == []
