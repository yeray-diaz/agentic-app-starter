"""Read-only operator/admin queries across all users, events and analytics.

Only reachable through `require_admin` (admin email session). Returns no credentials, session
tokens, OAuth identifiers or raw analytics visitor ids — just what the owner needs to operate
the service.
"""

from __future__ import annotations

import os
from collections import Counter
from typing import Any

from ..clock import Clock
from ..db import COLLECTIONS
from ..migrations import current_version
from ..repository import Repo
from .analytics import AnalyticsUseCases, retention_days  # scaffold:analytics
from .auth import auth_required


def _iso_now(clock: Clock, repo: Repo) -> str:
    return clock.now(repo).isoformat(timespec="seconds")


class AdminUseCases:
    def __init__(self, repo: Repo, clock: Clock) -> None:
        self.repo = repo
        self.clock = clock

    def overview(self) -> dict[str, Any]:
        counts = {name: len(self.repo.list_global(name)) for name in COLLECTIONS}
        return {
            "storage": "mongo" if self.repo.mongo else "json",
            "schemaVersion": current_version(self.repo),
            "authRequired": auth_required(),
            "analyticsRetentionDays": retention_days(),  # scaffold:analytics
            "counts": counts,
            "generatedAt": _iso_now(self.clock, self.repo),
            "appUrl": os.environ.get("STARTER_APP_URL", ""),
        }

    def users(self) -> dict[str, Any]:
        items = Counter(row.get("userId") for row in self.repo.list_global("items"))
        sessions = Counter(row.get("userId") for row in self.repo.list_global("sessions"))
        settings = {row.get("userId"): row for row in self.repo.list_global("settings")}

        users: list[dict[str, Any]] = []
        for u in self.repo.list_global("users"):
            uid = u.get("id", "")
            s = settings.get(uid) or {}
            users.append(
                {
                    "id": uid,
                    "email": u.get("email", ""),
                    "name": u.get("name", ""),
                    "providers": sorted((u.get("oauth") or {}).keys()),
                    "hasPassword": bool(u.get("passwordHash")),
                    "emailVerified": bool(u.get("emailVerified", False)),
                    "createdAt": u.get("createdAt", ""),
                    "onboarded": bool(s.get("onboarded", False)),
                    "timezone": s.get("timezone", ""),
                    "items": items.get(uid, 0),
                    "sessions": sessions.get(uid, 0),
                }
            )
        users.sort(key=lambda row: str(row.get("createdAt") or ""), reverse=True)
        return {"total": len(users), "users": users}

    def events(self, limit: int = 100, event_type: str = "", user_id: str = "") -> dict[str, Any]:
        limit = max(1, min(500, int(limit)))
        emails = {u.get("id"): u.get("email", "") for u in self.repo.list_global("users")}
        all_rows = self.repo.list_global("events")
        types = sorted({str(r.get("type")) for r in all_rows if r.get("type")})
        rows = all_rows
        if event_type:
            rows = [r for r in rows if r.get("type") == event_type]
        if user_id:
            rows = [r for r in rows if r.get("userId") == user_id]
        rows = sorted(rows, key=lambda r: str(r.get("at") or ""), reverse=True)
        events = []
        for r in rows[:limit]:
            uid = r.get("userId")
            events.append(
                {
                    "id": r.get("id", ""),
                    "type": r.get("type", ""),
                    "at": r.get("at", ""),
                    "userId": uid,
                    "userEmail": emails.get(uid, "Local workspace" if uid == "local" else (uid or "")),
                    "actor": r.get("actor", ""),
                    "requestId": r.get("requestId", ""),
                    "payload": r.get("payload") or {},
                }
            )
        return {"total": len(rows), "allTotal": len(all_rows), "types": types, "events": events}

    # scaffold:agent:start
    def tool_calls(self, limit: int = 100, tool: str = "") -> dict[str, Any]:
        limit = max(1, min(500, int(limit)))
        emails = {u.get("id"): u.get("email", "") for u in self.repo.list_global("users")}
        all_rows = self.repo.list_global("agent_tool_calls")
        tools = sorted({str(r.get("tool")) for r in all_rows if r.get("tool")})
        rows = [r for r in all_rows if not tool or r.get("tool") == tool]
        rows = sorted(rows, key=lambda r: str(r.get("at") or ""), reverse=True)
        calls = []
        for r in rows[:limit]:
            uid = r.get("userId")
            calls.append(
                {
                    "id": r.get("id", ""),
                    "tool": r.get("tool", ""),
                    "at": r.get("at", ""),
                    "userId": uid,
                    "userEmail": emails.get(uid, "Local workspace" if uid == "local" else (uid or "")),
                    "ok": bool(r.get("ok", True)),
                    "result": r.get("result", ""),
                    "error": r.get("error", ""),
                    "args": r.get("args") or {},
                    "actor": r.get("actor", ""),
                    "requestId": r.get("requestId", ""),
                }
            )
        return {"total": len(rows), "allTotal": len(all_rows), "tools": tools, "calls": calls}
    # scaffold:agent:end

    # scaffold:analytics:start
    def analytics(self, days: int = 7) -> dict[str, Any]:
        return AnalyticsUseCases(self.repo, self.clock).summary(days)
    # scaffold:analytics:end
