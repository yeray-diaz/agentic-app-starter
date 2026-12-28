"""Read side of the persisted domain event log (injectable use case)."""

from __future__ import annotations

from typing import Any

from ..repository import Repo


class EventLogUseCases:
    def __init__(self, repo: Repo) -> None:
        self.repo = repo

    def list(self, limit: int = 100, event_type: str | None = None) -> list[dict[str, Any]]:
        rows = self.repo.list("events")
        if event_type:
            rows = [r for r in rows if r.get("type") == event_type]
        rows.sort(key=lambda r: (r.get("at") or "", r.get("id") or ""), reverse=True)
        cap = max(1, min(int(limit or 100), 500))
        return [
            {
                "id": r["id"],
                "type": r.get("type", ""),
                "at": r.get("at", ""),
                "payload": r.get("payload") or {},
                "requestId": r.get("requestId"),
                "actor": r.get("actor"),
            }
            for r in rows[:cap]
        ]
