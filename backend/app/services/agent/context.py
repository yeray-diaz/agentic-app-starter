"""Tenant-scoped workspace read model supplied to the agent on every invocation.

Keep this compact and free of secrets: it is sent to Agent Engine and its configured model
provider. Extend it with your domain's read model (and keep `services/agent/tools.py` in sync).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from ...clock import Clock, clock
from ...repository import Repo, current_repo
from .. import google_calendar  # scaffold:calendar
from ..items import ItemUseCases
from .memory import notes

MAX_ITEMS = 50


def _profile(store: Repo) -> dict[str, Any]:
    rows = store.list("settings")
    row = rows[0] if rows else {}
    return {"name": row.get("name", ""), "timezone": row.get("timezone", "UTC"), "onboarded": bool(row.get("onboarded", True))}


def _items(store: Repo, clk: Clock, today: str) -> dict[str, Any]:
    use_cases = ItemUseCases(store, clk)
    rows = use_cases.list()[:MAX_ITEMS]
    return {
        "stats": use_cases.stats(today),
        "rows": [
            {
                "id": r.get("id"),
                "title": r.get("title"),
                "status": r.get("status"),
                "dueDate": r.get("dueDate"),
                "priority": r.get("priority"),
                "notes": str(r.get("notes") or "")[:400],
            }
            for r in rows
        ],
    }


def context(now: datetime | None = None, store: Repo | None = None) -> dict[str, Any]:
    """Compact, tenant-scoped snapshot of the caller's workspace."""
    repo = store or current_repo()
    local_now = now or clock.now(repo)
    return {
        "today": local_now.date().isoformat(),
        "now": local_now.isoformat(timespec="seconds"),
        "hour": round(local_now.hour + local_now.minute / 60, 2),
        "profile": _profile(repo),
        "items": _items(repo, clock, local_now.date().isoformat()),
        "calendar": google_calendar.calendar_context(local_now, repo),  # scaffold:calendar
        "notes": [{"text": n.get("text", ""), "createdAt": n.get("createdAt")} for n in notes(repo)[-10:]],
    }
