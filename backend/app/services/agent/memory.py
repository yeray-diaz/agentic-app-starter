"""Tenant-scoped conversation archive, notes and stable Agent Engine session ids.

Conversation state itself lives in the Agent Engine session checkpointer (keyed by the
`X-Session-ID` header). FastAPI keeps an archive for the UI, a small notes list, and one stable
session id per user so checkpointers/sandboxes are reused across turns. Clearing the
conversation rotates the session id so the checkpointer starts fresh.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from ...clock import clock
from ...repository import Repo, current_repo

MESSAGES = "agent_messages"
NOTES = "agent_notes"
SESSIONS = "agent_sessions"


def _now(store: Repo) -> datetime:
    return clock.now(store)


def _store_message(role: str, text: str, store: Repo | None = None) -> dict[str, Any]:
    repo = store or current_repo()
    return repo.insert(
        MESSAGES,
        {"role": role, "text": text, "date": clock.iso_today(repo), "ts": _now(repo).isoformat(timespec="microseconds")},
    )


def history(limit: int = 60, store: Repo | None = None) -> list[dict[str, Any]]:
    repo = store or current_repo()
    rows = sorted(repo.list(MESSAGES), key=lambda r: (r.get("ts") or "", r.get("id") or ""))
    return rows[-limit:]


def clear_history(store: Repo | None = None) -> None:
    repo = store or current_repo()
    for m in repo.list(MESSAGES):
        repo.delete(MESSAGES, m["id"])
    rotate_session_id(repo)


def notes(store: Repo | None = None) -> list[dict[str, Any]]:
    repo = store or current_repo()
    return sorted(repo.list(NOTES), key=lambda n: n.get("createdAt") or "")


def add_note(text: str, store: Repo | None = None) -> dict[str, Any]:
    repo = store or current_repo()
    return repo.insert(NOTES, {"text": text.strip()[:1000], "createdAt": _now(repo).isoformat(timespec="seconds")})


# ---------------------------------------------------------------- Agent Engine sessions


def current_session_id(store: Repo | None = None) -> str:
    """Stable Agent Engine X-Session-ID per user; reused so checkpointers/sandboxes are shared."""
    repo = store or current_repo()
    rows = repo.list(SESSIONS)
    if rows and rows[0].get("sessionId"):
        return str(rows[0]["sessionId"])
    sid = f"st-{uuid.uuid4().hex[:24]}"
    repo.upsert_by(SESSIONS, {}, {"sessionId": sid})
    return sid


def rotate_session_id(store: Repo | None = None) -> str:
    """Start a fresh Agent Engine session (used by Clear conversation) so checkpointer state resets."""
    repo = store or current_repo()
    sid = f"st-{uuid.uuid4().hex[:24]}"
    repo.upsert_by(SESSIONS, {}, {"sessionId": sid})
    return sid
