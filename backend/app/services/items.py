"""Example domain use cases: items.

This is the pattern every domain resource should follow:
  - a Pydantic input model (`ItemIn` / `ItemUpdate`) and stored model (`Item`)
  - a use-case class that receives its repository (and clock) through FastAPI DI
  - domain events published on the in-process bus for observability
  - tenant scoping handled entirely by the repository (no userId arguments here)
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from ..clock import Clock
from ..errors import NotFound
from ..events import bus
from ..models import ItemIn, ItemUpdate
from ..repository import Repo, new_id

COLLECTION = "items"


class ItemUseCases:
    def __init__(self, repo: Repo, clock: Clock) -> None:
        self.repo = repo
        self.clock = clock

    def list(self, status: str | None = None) -> list[dict[str, Any]]:
        rows = self.repo.list(COLLECTION, **({"status": status} if status else {}))
        rows.sort(key=lambda r: (_priority_rank(r), r.get("dueDate") or "9999-99-99", r.get("createdAt") or "", r.get("id") or ""))
        return rows

    def get(self, item_id: str) -> dict[str, Any]:
        row = self.repo.get(COLLECTION, item_id)
        if not row:
            raise NotFound("Item not found")
        return row

    def create(self, body: ItemIn) -> dict[str, Any]:
        doc = {
            **body.model_dump(),
            "createdAt": _iso_now(),
            "updatedAt": _iso_now(),
            "completedAt": _iso_now() if body.status == "done" else None,
        }
        row = self.repo.insert(COLLECTION, doc)
        bus.publish("ItemCreated", itemId=row["id"], status=row["status"], priority=row["priority"])
        return row

    def update(self, item_id: str, body: ItemUpdate) -> dict[str, Any]:
        current = self.get(item_id)
        previous_status = current.get("status")
        patch = body.model_dump(exclude_unset=True)
        if "title" in patch and patch["title"] is None:
            patch.pop("title")
        if "notes" in patch and patch["notes"] is None:
            patch["notes"] = ""
        if "status" in patch and patch["status"] is None:
            patch.pop("status")
        if "priority" in patch and patch["priority"] is None:
            patch.pop("priority")
        patch["updatedAt"] = _iso_now()
        if "status" in patch and patch["status"] != previous_status:
            patch["completedAt"] = _iso_now() if patch["status"] == "done" else None
        row = self.repo.update(COLLECTION, item_id, patch)
        if not row:
            raise NotFound("Item not found")
        if patch.get("status") == "done" and previous_status != "done":
            bus.publish("ItemCompleted", itemId=item_id)
        else:
            bus.publish("ItemUpdated", itemId=item_id)
        return row

    def delete(self, item_id: str) -> None:
        if not self.repo.delete(COLLECTION, item_id):
            raise NotFound("Item not found")
        bus.publish("ItemDeleted", itemId=item_id)

    def stats(self, today: str | None = None) -> dict[str, int]:
        rows = self.repo.list(COLLECTION)
        open_rows = [r for r in rows if r.get("status") != "done"]
        today = today or self.clock.iso_today(self.repo)
        overdue = [r for r in open_rows if r.get("dueDate") and r["dueDate"] < today]
        due_today = [r for r in open_rows if r.get("dueDate") == today]
        return {
            "total": len(rows),
            "open": len(open_rows),
            "done": len(rows) - len(open_rows),
            "overdue": len(overdue),
            "dueToday": len(due_today),
        }

    def seed_examples(self, titles: list[str] | None = None) -> list[dict[str, Any]]:
        """Optional helper for a domain: insert a few example rows into the current tenant.

        Not wired to any route by default (the starter ships with an empty workspace). Call it
        from your own onboarding flow or tests.
        """
        created: list[dict[str, Any]] = []
        for title in titles or ["Try creating an item", "Ask the agent to add one", "Mark this one done"]:
            created.append(self.create(ItemIn(title=title)))
        return created


def _priority_rank(row: dict[str, Any]) -> int:
    # Lower number = more important: priority 1 (high) first.
    return int(row.get("priority") or 2)


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# Kept for symmetry with other services; new ids come from the repository.
__all__ = ["COLLECTION", "ItemUseCases", "new_id"]
