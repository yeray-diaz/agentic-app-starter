"""Dependency injection / app wiring: request-scoped repository from app.state and overrides."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.db import JsonStore
from app.dependencies import get_repo
from app.main import create_app
from app.repository import Repo, repo as default_repo


class _FakeClock:
    def __init__(self, frozen):
        self._frozen = frozen

    def now(self, store=None):
        return self._frozen

    def today(self, store=None):
        return self._frozen.date()

    def iso_today(self, store=None):
        return self._frozen.date().isoformat()


def test_app_state_repo_is_used_instead_of_module_default(tmp_path):
    alt = create_app()
    alt.state.repo = Repo(json_store=JsonStore(str(tmp_path / "alt")))
    client = TestClient(alt)

    reg = client.post("/api/auth/register", json={"email": "alt@example.com", "password": "password-123"})
    assert reg.status_code == 201
    token = reg.json()["token"]
    h = {"Authorization": f"Bearer {token}"}
    assert client.post("/api/items", json={"title": "In alternate store"}, headers=h).status_code == 201
    assert [i["title"] for i in client.get("/api/items", headers=h).json()] == ["In alternate store"]

    # The module-level default store was never touched.
    assert default_repo.list_global("users") == []
    assert default_repo.list_global("items") == []


def test_dependency_overrides_can_replace_repo_and_clock(tmp_path):
    from datetime import datetime, timezone

    alt = create_app()
    store = Repo(json_store=JsonStore(str(tmp_path / "override")))
    frozen = datetime(2030, 6, 1, 12, 0, tzinfo=timezone.utc)
    alt.dependency_overrides[get_repo] = lambda: store
    alt.state.clock = _FakeClock(frozen)
    client = TestClient(alt)

    created = client.post("/api/items", json={"title": "Due today", "dueDate": "2030-06-01"})
    assert created.status_code == 201
    assert store.list("items")[0]["title"] == "Due today"

    from app.clock import Clock
    from app.services.items import ItemUseCases
    from app.tenancy import run_as

    clock = Clock()
    clock.freeze(frozen)
    with run_as("local"):
        assert ItemUseCases(store, clock).stats()["dueToday"] == 1
        # scaffold:agent:start
        from app.services.agent.context import context

        snapshot = context(frozen, store)
        assert snapshot["today"] == "2030-06-01" and snapshot["items"]["stats"]["dueToday"] == 1
        # scaffold:agent:end
    assert default_repo.list_global("items") == []
