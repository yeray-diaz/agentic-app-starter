"""Audit trail for agent tool calls.

Every tool invocation made by the agent is appended to the tenant-scoped `agent_tool_calls`
collection. Arguments pass through the same sanitizer as domain events (credential-like keys
redacted, sizes bounded) so secrets never land in the audit trail. Persistence is best-effort:
a failing sink must never break a conversation.
"""

from __future__ import annotations

import logging
from datetime import timezone
from typing import Any

from ...clock import clock
from ...eventlog import sanitize
from ...repository import Repo, current_repo
from ...request_context import current_request_id
from ...tenancy import auth_mode

log = logging.getLogger("starter.agent.audit")
COLLECTION = "agent_tool_calls"
MAX_RESULT = 1200


def record_tool_call(
    tool: str,
    args: dict[str, Any] | None,
    *,
    ok: bool,
    result: str = "",
    error: str = "",
    store: Repo | None = None,
) -> dict[str, Any] | None:
    repo = store or current_repo()
    try:
        row = {
            "tool": (tool or "unknown")[:80],
            "args": sanitize(args or {}),
            "ok": bool(ok),
            "result": (result or "")[:MAX_RESULT],
            "error": (error or "")[:500],
            "actor": auth_mode(),
            "requestId": current_request_id(),
            "at": clock.now(repo).astimezone(timezone.utc).isoformat(timespec="seconds"),
        }
        return repo.insert(COLLECTION, row)
    except Exception:  # noqa: BLE001 — audit must never break the agent
        log.exception("failed to persist agent tool-call audit for %s", tool)
        return None


def tool_calls(limit: int = 50, store: Repo | None = None) -> list[dict[str, Any]]:
    repo = store or current_repo()
    limit = max(1, min(200, int(limit)))
    rows = sorted(repo.list(COLLECTION), key=lambda r: (r.get("at") or "", r.get("id") or ""), reverse=True)
    return rows[:limit]
