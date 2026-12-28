"""Repository abstraction: JSON store + Mongo store (mongomock) + transactions + migrations."""

from __future__ import annotations

import pytest

from app.db import JsonStore
from app.repository import Repo
from app.tenancy import LOCAL_USER, run_as


@pytest.fixture
def json_repo(tmp_path):
    return Repo(json_store=JsonStore(str(tmp_path / "data")))


def test_json_repo_crud_and_tenant_scoping(json_repo):
    with run_as("alice"):
        item = json_repo.insert("items", {"title": "Alice item"})
        assert item["userId"] == "alice" and item["id"]
        assert json_repo.get("items", item["id"])["title"] == "Alice item"
        json_repo.update("items", item["id"], {"title": "Renamed"})
        assert json_repo.get("items", item["id"])["title"] == "Renamed"
        assert [r["id"] for r in json_repo.list("items")] == [item["id"]]
        assert json_repo.list("items", title="Nope") == []

    with run_as("bob"):
        assert json_repo.get("items", item["id"]) is None
        assert json_repo.list("items") == []
        assert json_repo.update("items", item["id"], {"title": "Hijack"}) is None
        assert json_repo.delete("items", item["id"]) is False
        assert json_repo.unset("items", item["id"], ["title"]) is None

    with run_as("alice"):
        assert json_repo.get("items", item["id"])["title"] == "Renamed"
        assert json_repo.delete("items", item["id"]) is True
        assert json_repo.list("items") == []


def test_json_repo_global_collections_and_upsert(json_repo):
    with run_as("alice"):
        row = json_repo.insert("users", {"email": "a@example.com"})
        assert "userId" not in row
    with run_as("bob"):
        assert json_repo.get("users", row["id"])["email"] == "a@example.com"
        json_repo.upsert_by("settings", {}, {"timezone": "UTC", "onboarded": False})
        updated = json_repo.upsert_by("settings", {}, {"timezone": "Europe/Madrid"})
        assert updated["timezone"] == "Europe/Madrid"
        assert len(json_repo.list("settings")) == 1
    with run_as("carol"):
        assert json_repo.list("settings") == []


def test_json_repo_transaction_rolls_back_all_collections(json_repo):
    with run_as("alice"):
        json_repo.insert("items", {"id": "keep", "title": "Before"})
        with pytest.raises(RuntimeError):
            with json_repo.transaction():
                json_repo.insert("items", {"id": "new", "title": "During"})
                json_repo.update("items", "keep", {"title": "Changed"})
                raise RuntimeError("boom")
        rows = {r["id"]: r for r in json_repo.list("items")}
        assert set(rows) == {"keep"} and rows["keep"]["title"] == "Before"

        with json_repo.transaction():
            json_repo.insert("items", {"id": "committed", "title": "Ok"})
        assert {r["id"] for r in json_repo.list("items")} == {"keep", "committed"}


def test_json_repo_ping_creates_dir(tmp_path):
    repo = Repo(json_store=JsonStore(str(tmp_path / "fresh")))
    assert repo.ping() is True


def test_mongo_repo_crud_scoping_indexes_and_ping():
    mongomock = pytest.importorskip("mongomock")
    from app.db import MongoStore

    client = mongomock.MongoClient()
    store = MongoStore(client=client, db_name="starter_test")
    repo = Repo(mongo=store)

    with run_as("alice"):
        item = repo.insert("items", {"title": "Mongo item", "status": "open"})
        assert repo.get("items", item["id"])["title"] == "Mongo item"
        assert repo.list("items", status="open")[0]["id"] == item["id"]
        updated = repo.update("items", item["id"], {"status": "done"})
        assert updated["status"] == "done"
        assert repo.get("items", item["id"])["status"] == "done"
        up = repo.upsert_by("settings", {}, {"timezone": "UTC"})
        up2 = repo.upsert_by("settings", {}, {"timezone": "Europe/Madrid"})
        assert up2["timezone"] == "Europe/Madrid" and len(repo.list("settings")) == 1
        assert up["id"] == up2["id"]
    with run_as("bob"):
        assert repo.get("items", item["id"]) is None
        assert repo.list("items") == []
        assert repo.update("items", item["id"], {"title": "Hijack"}) is None
        assert repo.delete("items", item["id"]) is False
    with run_as("alice"):
        assert repo.delete("items", item["id"]) is True
        assert repo.list("items") == []

    # Unique indexes are created (email + token hash + state).
    indexes = client["starter_test"]["users"].index_information()
    assert any(info.get("unique") for info in indexes.values())
    assert repo.ping() is True


def test_mongo_repo_global_collections_and_unset():
    mongomock = pytest.importorskip("mongomock")
    from app.db import MongoStore

    repo = Repo(mongo=MongoStore(client=mongomock.MongoClient(), db_name="starter_test"))
    with run_as("alice"):
        user = repo.insert("users", {"email": "a@example.com"})
    with run_as("bob"):
        assert repo.get("users", user["id"])["email"] == "a@example.com"
        repo.upsert_by("settings", {}, {"timezone": "UTC", "legacy": True})
        row = repo.list("settings")[0]
        repo.unset("settings", row["id"], ["legacy"])
        assert "legacy" not in repo.list("settings")[0]
        with repo.transaction():
            repo.insert("items", {"title": "No tx needed"})
        assert len(repo.list("items")) == 1


def test_migrations_backfill_legacy_docs_and_are_idempotent(json_repo):
    from app.migrations import current_version, run_migrations

    assert current_version(json_repo) == 0
    # Simulate a pre-tenancy document without userId.
    json_repo.json._load("items")["legacy"] = {"id": "legacy", "title": "Old row"}
    json_repo.json._save("items")

    assert run_migrations(json_repo) == 1
    assert current_version(json_repo) == 1
    assert json_repo.list_global("items")[0]["userId"] == LOCAL_USER
    assert run_migrations(json_repo) == 1  # idempotent
    assert json_repo.get("meta", "schema")["version"] == 1
