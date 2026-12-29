"""Agent workflows: proposal generation, approval/rejection and scheduled runner."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from app.repository import repo
from app.services.agent.engine import agent_engine
from app.services.workflows import run_due_workflows

AGENT_ENV = {
    "STARTER_AGENT_ENGINE_PROJECT_ID": "proj-test",
    "STARTER_AGENT_ENGINE_WORKSPACE_ID": "ws-test",
    "STARTER_AGENT_ENGINE_CLIENT_ID": "client-id",
    "STARTER_AGENT_ENGINE_CLIENT_SECRET": "client-secret",
    "STARTER_AGENT_ENGINE_BASE_URL": "https://engine.example.test",
    "STARTER_AGENT_TOOL_SECRET": "tool-secret-for-tests-0123456789abcdef",
    "STARTER_AGENT_ENGINE_MEMORY": "0",
}


@pytest.fixture(autouse=True)
def _agent_env(monkeypatch):
    for k, v in AGENT_ENV.items():
        monkeypatch.setenv(k, v)


def _proposal_reply(*, title="Plan launch week", items=None):
    return json.dumps(
        {
            "title": title,
            "summary": "Turn launch prep into three concrete items.",
            "rationale": ["No open items exist yet", "Agent keeps the plan small"],
            "details": ["Prepare checklist"],
            "items": items
            or [
                {"title": "Draft launch checklist", "notes": "Cover QA and comms", "dueDate": "2026-12-31", "priority": 1},
                {"title": "Review pricing page", "priority": 2},
            ],
        }
    )


def test_weekly_review_creates_pending_proposal_and_approval_applies_items(client, register_user, auth_headers, monkeypatch):
    user = register_user()
    h = auth_headers(user["token"])

    captured: list[dict] = []

    def fake_invoke(payload, timeout=90.0, session_id=None):
        captured.append(payload)
        return _proposal_reply(title="Weekly workspace plan")

    monkeypatch.setattr(agent_engine, "invoke", fake_invoke)
    res = client.post("/api/agent/workflows/weekly-review", headers=h)
    assert res.status_code == 200
    proposal = res.json()
    assert proposal["status"] == "pending" and proposal["kind"] == "item_plan"
    assert proposal["title"] == "Weekly workspace plan"
    assert proposal["payload"]["items"][0]["title"] == "Draft launch checklist"
    assert captured[0]["task"] == "proposal" and "weekly" in captured[0]["message"].lower()

    # Pending proposal does not change the workspace until approval.
    assert client.get("/api/items", headers=h).json() == []
    pending = client.get("/api/agent/proposals?status=pending", headers=h).json()
    assert [p["id"] for p in pending] == [proposal["id"]]

    approved = client.post(f"/api/agent/proposals/{proposal['id']}/approve", headers=h)
    assert approved.status_code == 200
    body = approved.json()
    assert body["status"] == "approved" and body["decidedAt"] and body["result"]["count"] == 2
    items = client.get("/api/items", headers=h).json()
    assert [i["title"] for i in items] == ["Draft launch checklist", "Review pricing page"]
    assert items[0]["dueDate"] == "2026-12-31" and items[0]["priority"] == 1
    assert client.get("/api/agent/proposals?status=pending", headers=h).json() == []
    assert client.post(f"/api/agent/proposals/{proposal['id']}/approve", headers=h).status_code == 409

    events = client.get("/api/events", headers=h).json()
    assert {"AgentProposalCreated", "AgentProposalApproved", "ItemCreated"} <= {e["type"] for e in events}


def test_plan_items_rejects_and_validates_input(client, register_user, auth_headers, monkeypatch):
    h = auth_headers(register_user()["token"])
    monkeypatch.setattr(agent_engine, "invoke", lambda payload, timeout=90.0, session_id=None: _proposal_reply(title="Launch plan"))

    created = client.post("/api/agent/workflows/plan-items", json={"goal": "Prepare launch", "notes": "keep it small"}, headers=h)
    assert created.status_code == 200
    proposal = created.json()
    assert proposal["workflow"] == "item_planner" and proposal["kind"] == "item_plan"
    rejected = client.post(f"/api/agent/proposals/{proposal['id']}/reject", headers=h).json()
    assert rejected["status"] == "rejected" and rejected["decidedAt"]
    assert client.post(f"/api/agent/proposals/{proposal['id']}/reject", headers=h).status_code == 409
    assert client.get("/api/items", headers=h).json() == []
    assert client.post("/api/agent/workflows/plan-items", json={"goal": ""}, headers=h).status_code == 422


def test_workflow_validation_and_tenant_scoping(client, register_user, auth_headers, monkeypatch):
    alice = register_user(email="alice@example.com")
    bob = register_user(email="bob@example.com")
    ha, hb = auth_headers(alice["token"]), auth_headers(bob["token"])

    monkeypatch.setattr(agent_engine, "invoke", lambda payload, timeout=90.0, session_id=None: "not json")
    bad = client.post("/api/agent/workflows/weekly-review", headers=ha)
    assert bad.status_code == 503 and "invalid proposal" in bad.json()["detail"].lower()

    monkeypatch.setattr(agent_engine, "invoke", lambda payload, timeout=90.0, session_id=None: _proposal_reply())
    proposal = client.post("/api/agent/workflows/weekly-review", headers=ha).json()
    assert client.get("/api/agent/proposals", headers=hb).json() == []
    assert client.post(f"/api/agent/proposals/{proposal['id']}/approve", headers=hb).status_code == 404
    assert client.post("/api/agent/proposals/nope/approve", headers=ha).status_code == 404
    assert client.get("/api/agent/proposals?status=weird", headers=ha).status_code == 422


def test_daily_brief_endpoint(client, register_user, auth_headers, monkeypatch):
    h = auth_headers(register_user()["token"])
    monkeypatch.setattr(
        agent_engine,
        "invoke",
        lambda payload, timeout=90.0, session_id=None: json.dumps({"title": "Ready to plan", "message": "Two items are open. What matters most today?", "tone": "focus", "chips": [{"label": "Plan", "prompt": "Plan my week"}]}),
    )
    res = client.post("/api/agent/workflows/daily-brief", headers=h)
    assert res.status_code == 200
    assert res.json()["title"] == "Ready to plan" and res.json()["surface"] == "dashboard"


def test_scheduled_workflow_runner_runs_once_per_week_and_day(client, register_user, auth_headers, monkeypatch):
    user = register_user(timezone="UTC")
    uid = user["user"]["id"]
    h = auth_headers(user["token"])
    client.post("/api/items", json={"title": "Existing item"}, headers=h)
    monkeypatch.setenv("STARTER_DAILY_BRIEF_HOUR", "23")
    monkeypatch.setenv("STARTER_WEEKLY_REVIEW_DAY", "6")  # Sunday
    monkeypatch.setenv("STARTER_WEEKLY_REVIEW_HOUR", "18")

    calls: list[str] = []

    from app.services.workflows import WorkflowUseCases

    def fake_review(self):
        calls.append("weekly")
        return {"id": "p1", "status": "pending"}

    monkeypatch.setattr(WorkflowUseCases, "run_weekly_review", fake_review)
    # Sunday 2026-12-27 18:30 UTC is ISO week 52 of 2026.
    sunday = datetime(2026, 12, 27, 18, 30, tzinfo=timezone.utc)
    stats = run_due_workflows(sunday, repo)
    assert stats["weeklyReviews"] == 1 and stats["dailyBriefs"] == 0 and calls == ["weekly"]
    stats2 = run_due_workflows(sunday, repo)
    assert stats2["weeklyReviews"] == 0 and calls == ["weekly"]

    # Next Sunday creates a fresh proposal for the new ISO week.
    next_sunday = datetime(2027, 1, 3, 18, 30, tzinfo=timezone.utc)
    stats3 = run_due_workflows(next_sunday, repo)
    assert stats3["weeklyReviews"] == 1 and calls == ["weekly", "weekly"]
    runs = repo.list_global("workflow_runs")
    assert len([r for r in runs if str(r.get("key")).startswith("weekly_review:")]) == 2
    assert all(r.get("userId") == uid for r in runs if str(r.get("key")).startswith("weekly_review:"))

    # Skipped before the configured hour.
    stats_early = run_due_workflows(datetime(2027, 1, 10, 17, 0, tzinfo=timezone.utc), repo)
    assert stats_early["weeklyReviews"] == 0
