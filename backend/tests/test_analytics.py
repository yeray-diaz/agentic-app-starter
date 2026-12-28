"""First-party analytics ingestion, aggregation, token protection and retention."""

from __future__ import annotations

from datetime import datetime, timezone

from app.clock import clock


def test_ingest_filters_names_cleans_paths_and_links_account(client, register_user, auth_headers):
    user = register_user()
    h = auth_headers(user["token"])
    res = client.post(
        "/api/analytics/events",
        json={
            "events": [
                {"name": "pageview", "path": "/items/abc123?token=secret#frag", "referrer": "https://news.example.com/article", "visitorId": "visitor-1"},
                {"name": "not_allowed", "path": "/"},
                {"name": "item_created", "props": {"priority": 1, "source": "ui", "bad key": "ignored", "nested": {"x": 1}}},
            ]
        },
        headers=h,
    )
    assert res.status_code == 200 and res.json() == {"ok": True, "accepted": 2}

    from app.repository import repo

    rows = repo.list_global("analytics_events")
    assert len(rows) == 2
    pv = next(r for r in rows if r["name"] == "pageview")
    assert pv["path"] == "/items/:id" and "secret" not in str(pv)
    assert pv["referrer"] == "news.example.com" and pv["visitorId"] == "visitor-1"
    assert pv["userId"] == user["user"]["id"]
    created = next(r for r in rows if r["name"] == "item_created")
    assert created["props"] == {"priority": 1, "source": "ui"}


def test_anonymous_ingest_has_no_user(client):
    res = client.post("/api/analytics/events", json={"events": [{"name": "pageview", "path": "/"}]})
    assert res.status_code == 200 and res.json()["accepted"] == 1
    from app.repository import repo

    assert repo.list_global("analytics_events")[0]["userId"] is None


def test_batch_is_bounded(client):
    events = [{"name": "pageview", "path": f"/{i}"} for i in range(40)]
    res = client.post("/api/analytics/events", json={"events": events})
    assert res.status_code == 422  # max_length=25 on the batch model


def test_summary_requires_configured_token(client, monkeypatch, register_user, auth_headers):
    user = register_user()
    h = auth_headers(user["token"])
    events = [
        {"name": "pageview", "path": "/", "referrer": "https://google.example.com/search?q=starter", "visitorId": "v1"},
        {"name": "pageview", "path": "/", "visitorId": "v2"},
        {"name": "pageview", "path": "/login", "visitorId": "v1"},
        {"name": "item_created", "visitorId": "v1", "props": {"source": "ui"}},
    ]
    client.post("/api/analytics/events", json={"events": events}, headers=h)

    assert client.get("/api/analytics/summary").status_code == 503  # not configured
    monkeypatch.setenv("STARTER_ANALYTICS_TOKEN", "analytics-secret")
    assert client.get("/api/analytics/summary", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/api/analytics/summary").status_code == 401

    res = client.get("/api/analytics/summary?days=7", headers={"Authorization": "Bearer analytics-secret"})
    assert res.status_code == 200
    data = res.json()
    assert data["ok"] is True and data["days"] == 7 and len(data["daily"]) == 7
    assert data["totals"] == {"pageviews": 3, "events": 1, "visitors": 2, "signedInEvents": 4}
    assert data["pages"][0] == {"path": "/", "pageviews": 2, "visitors": 2}
    assert data["referrers"] == [{"host": "google.example.com", "pageviews": 1}]
    assert data["eventCounts"] == {"pageview": 3, "item_created": 1}
    assert data["breakdowns"]["item_created"]["source"] == {"ui": 1}
    # X-Analytics-Token header works too.
    assert client.get("/api/analytics/summary", headers={"X-Analytics-Token": "analytics-secret"}).status_code == 200


def test_json_retention_prunes_old_events_on_write(client, monkeypatch):
    import os

    if os.environ.get("STARTER_TEST_MONGO") == "1":
        import pytest

        pytest.skip("JSON fallback prunes on write; MongoDB uses a TTL index instead")
    monkeypatch.setenv("STARTER_ANALYTICS_RETENTION_DAYS", "7")
    clock.freeze(datetime(2030, 1, 1, 12, 0, tzinfo=timezone.utc))
    client.post("/api/analytics/events", json={"events": [{"name": "pageview", "path": "/old"}]})
    clock.freeze(datetime(2030, 1, 20, 12, 0, tzinfo=timezone.utc))
    client.post("/api/analytics/events", json={"events": [{"name": "pageview", "path": "/new"}]})

    from app.repository import repo

    rows = repo.list_global("analytics_events")
    assert [r["path"] for r in rows] == ["/new"]

    monkeypatch.setenv("STARTER_ANALYTICS_TOKEN", "t")
    summary = client.get("/api/analytics/summary?days=30", headers={"Authorization": "Bearer t"}).json()
    assert summary["totals"]["pageviews"] == 1 and summary["daily"][-1]["pageviews"] == 1
    assert summary["pages"] == [{"path": "/new", "pageviews": 1, "visitors": 1}]


def test_allowed_event_names_match_frontend():
    """Guard against drift between backend allowlist and frontend tracker."""
    import re
    from pathlib import Path

    from app.services.analytics import ALLOWED_EVENTS

    ts = (Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "analytics.ts").read_text(encoding="utf-8")
    block = re.search(r"export type AnalyticsEventName =([\s\S]*?)\n\n", ts)
    assert block, "AnalyticsEventName type not found in frontend/src/lib/analytics.ts"
    names = set(re.findall(r"'([a-z_]+)'", block.group(1)))
    assert names == set(ALLOWED_EVENTS)
