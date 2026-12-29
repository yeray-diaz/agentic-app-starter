"""Workspace maintenance use cases: export backup and reset."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from ..db import COLLECTIONS
from ..migrations import current_version
from ..repository import Repo
from ..tenancy import GLOBAL_COLLECTIONS

# Credentials, sessions, OAuth state, push endpoints, calendar tokens and agent runtime state are
# never part of a workspace backup; analytics is global.
EXPORT_EXCLUDED = {
    "users",
    "sessions",
    "oauth_states",  # scaffold:oauth
    "analytics_events",  # scaffold:analytics
    "push_subscriptions",  # scaffold:push
    "agent_insights",  # scaffold:agent
    "agent_sessions",  # scaffold:agent
    "agent_tool_calls",  # scaffold:agent
    "calendar_accounts",  # scaffold:calendar
    "email_log",
}
# Device-level notification choices survive "Start fresh" (workspace content is wiped).
KEEP_ON_RESET = {
    "settings",
    "notification_prefs",  # scaffold:push
    "push_subscriptions",  # scaffold:push
    "calendar_accounts",  # scaffold:calendar
    "email_prefs",
}


class MaintenanceUseCases:
    def __init__(self, repo: Repo) -> None:
        self.repo = repo

    def export(self) -> dict[str, Any]:
        """Full JSON backup of the current user's data (never credentials, sessions or OAuth state)."""
        return {
            "exportedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "schemaVersion": current_version(self.repo),
            "collections": {name: self.repo.list(name) for name in COLLECTIONS if name not in EXPORT_EXCLUDED},
        }

    def reset(self, keep_settings: bool = True) -> dict[str, Any]:
        """Wipe the current user's workspace content (items, events, agent history/notes)."""
        names = [c for c in COLLECTIONS if c not in GLOBAL_COLLECTIONS and (keep_settings is False or c not in KEEP_ON_RESET)]
        removed = 0
        for name in names:
            for row in self.repo.list(name):
                self.repo.delete(name, row["id"])
                removed += 1
        return {"ok": True, "removed": removed}
