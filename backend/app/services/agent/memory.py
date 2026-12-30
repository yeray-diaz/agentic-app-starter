"""Tenant-scoped agent conversations, message archive, notes and Agent Engine session ids.

Each conversation owns its own Agent Engine session id (sent as the `X-Session-ID` header) and
its own archived messages. Legacy single-conversation data is migrated lazily into a default
conversation the first time conversations or messages are read.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import datetime
from typing import Any

from ...clock import clock
from ...errors import NotFound
from ...repository import Repo, current_repo

MESSAGES = "agent_messages"
NOTES = "agent_notes"
SESSIONS = "agent_sessions"
CONVERSATIONS = "agent_conversations"
DEFAULT_TITLE = "New conversation"
SESSION_PREFIX = "st-"


def _now(store: Repo) -> datetime:
    return clock.now(store)


def _iso_now(store: Repo) -> str:
    return _now(store).isoformat(timespec="microseconds")


def _new_session_id() -> str:
    return f"{SESSION_PREFIX}{uuid.uuid4().hex[:24]}"


def _derive_title(text: str) -> str:
    clean = " ".join((text or "").split()).strip()
    if not clean:
        return DEFAULT_TITLE
    return clean if len(clean) <= 60 else clean[:59].rstrip() + "…"


def _message_key(row: dict[str, Any]) -> tuple[str, str]:
    return (str(row.get("ts") or ""), str(row.get("id") or ""))


def _conversation_key(row: dict[str, Any]) -> tuple[str, str]:
    return (str(row.get("updatedAt") or row.get("createdAt") or ""), str(row.get("id") or ""))


def _sorted_conversations(repo: Repo) -> list[dict[str, Any]]:
    return sorted(repo.list(CONVERSATIONS), key=_conversation_key, reverse=True)


def _conversation_view(conv: dict[str, Any], messages: list[dict[str, Any]]) -> dict[str, Any]:
    closed_at = conv.get("closedAt")
    preview = ""
    if messages:
        preview = str(messages[-1].get("text") or "").strip().replace("\n", " ")[:160]
    return {
        "id": conv["id"],
        "title": conv.get("title") or DEFAULT_TITLE,
        "createdAt": conv.get("createdAt"),
        "updatedAt": conv.get("updatedAt") or conv.get("createdAt"),
        "closed": bool(closed_at),
        "closedAt": closed_at,
        "messageCount": len(messages),
        "preview": preview,
    }


def ensure_conversations(repo: Repo) -> list[dict[str, Any]]:
    """Migrate legacy messages into a default conversation and repair orphan messages."""
    messages = sorted(repo.list(MESSAGES), key=_message_key)
    conversations = _sorted_conversations(repo)
    if conversations:
        orphans = [m for m in messages if not m.get("conversationId")]
        if orphans:
            target = next((c for c in conversations if not c.get("closedAt")), conversations[0])
            for message in orphans:
                repo.update(MESSAGES, message["id"], {"conversationId": target["id"]})
            repo.update(CONVERSATIONS, target["id"], {"updatedAt": orphans[-1].get("ts") or _iso_now(repo)})
        return _sorted_conversations(repo)
    if not messages:
        return []
    first_user = next((m for m in messages if m.get("role") == "user" and str(m.get("text") or "").strip()), None)
    created = str(messages[0].get("ts") or _iso_now(repo))
    updated = str(messages[-1].get("ts") or created)
    sessions = repo.list(SESSIONS)
    session_id = str(sessions[0]["sessionId"]) if sessions and sessions[0].get("sessionId") else _new_session_id()
    conv = repo.insert(
        CONVERSATIONS,
        {
            "title": _derive_title(str(first_user.get("text") or "")) if first_user else DEFAULT_TITLE,
            "sessionId": session_id,
            "createdAt": created,
            "updatedAt": updated,
            "closedAt": None,
        },
    )
    for message in messages:
        if not message.get("conversationId"):
            repo.update(MESSAGES, message["id"], {"conversationId": conv["id"]})
    return [conv]


def _create_conversation_doc(repo: Repo, title: str | None = None) -> dict[str, Any]:
    now = _iso_now(repo)
    clean_title = " ".join((title or "").split()).strip()[:120] or DEFAULT_TITLE
    return repo.insert(
        CONVERSATIONS,
        {
            "title": clean_title,
            "sessionId": _new_session_id(),
            "createdAt": now,
            "updatedAt": now,
            "closedAt": None,
        },
    )


def list_conversations(store: Repo | None = None) -> list[dict[str, Any]]:
    repo = store or current_repo()
    conversations = ensure_conversations(repo)
    by_conversation: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for message in sorted(repo.list(MESSAGES), key=_message_key):
        conversation_id = message.get("conversationId")
        if conversation_id:
            by_conversation[str(conversation_id)].append(message)
    return [_conversation_view(c, by_conversation.get(c["id"], [])) for c in conversations]


def create_conversation(title: str | None = None, store: Repo | None = None) -> dict[str, Any]:
    repo = store or current_repo()
    ensure_conversations(repo)
    conv = _create_conversation_doc(repo, title)
    return _conversation_view(conv, [])


def get_conversation(conversation_id: str, store: Repo | None = None) -> dict[str, Any]:
    repo = store or current_repo()
    ensure_conversations(repo)
    conv = repo.get(CONVERSATIONS, conversation_id)
    if not conv:
        raise NotFound("Conversation not found")
    return conv


def conversation_messages(conversation_id: str, limit: int = 200, store: Repo | None = None) -> list[dict[str, Any]]:
    repo = store or current_repo()
    conv = get_conversation(conversation_id, repo)
    rows = sorted(repo.list(MESSAGES, conversationId=conv["id"]), key=_message_key)
    return rows[-limit:]


def open_conversation(store: Repo | None = None, *, create: bool = False) -> dict[str, Any] | None:
    repo = store or current_repo()
    conversations = ensure_conversations(repo)
    for conv in conversations:
        if not conv.get("closedAt"):
            return conv
    if create:
        return _create_conversation_doc(repo)
    return None


def _active_conversation(repo: Repo) -> dict[str, Any] | None:
    conversations = ensure_conversations(repo)
    for conv in conversations:
        if not conv.get("closedAt"):
            return conv
    return conversations[0] if conversations else None


def close_conversation(conversation_id: str, store: Repo | None = None) -> dict[str, Any]:
    repo = store or current_repo()
    conv = get_conversation(conversation_id, repo)
    if not conv.get("closedAt"):
        now = _iso_now(repo)
        repo.update(CONVERSATIONS, conversation_id, {"closedAt": now, "updatedAt": now})
        conv = repo.get(CONVERSATIONS, conversation_id) or conv
    messages = sorted(repo.list(MESSAGES, conversationId=conversation_id), key=_message_key)
    return _conversation_view(conv, messages)


def delete_conversation(conversation_id: str, store: Repo | None = None) -> None:
    repo = store or current_repo()
    get_conversation(conversation_id, repo)
    for message in repo.list(MESSAGES, conversationId=conversation_id):
        repo.delete(MESSAGES, message["id"])
    repo.delete(CONVERSATIONS, conversation_id)


def _store_message(role: str, text: str, store: Repo | None = None, conversation_id: str | None = None) -> dict[str, Any]:
    repo = store or current_repo()
    if conversation_id:
        conv = get_conversation(conversation_id, repo)
    else:
        conv = open_conversation(repo, create=True)
        assert conv is not None
        conversation_id = conv["id"]
    now = _now(repo)
    ts = now.isoformat(timespec="microseconds")
    message = repo.insert(
        MESSAGES,
        {
            "role": role,
            "text": text,
            "date": clock.iso_today(repo),
            "ts": ts,
            "conversationId": conversation_id,
        },
    )
    patch: dict[str, Any] = {"updatedAt": ts}
    title = conv.get("title") or DEFAULT_TITLE
    if role == "user" and title == DEFAULT_TITLE:
        patch["title"] = _derive_title(text)
    repo.update(CONVERSATIONS, conversation_id, patch)
    return message


def history(limit: int = 60, store: Repo | None = None, conversation_id: str | None = None) -> list[dict[str, Any]]:
    repo = store or current_repo()
    if conversation_id:
        return conversation_messages(conversation_id, limit=limit, store=repo)
    conv = _active_conversation(repo)
    if not conv:
        return []
    rows = sorted(repo.list(MESSAGES, conversationId=conv["id"]), key=_message_key)
    return rows[-limit:]


def clear_history(store: Repo | None = None) -> None:
    """Legacy clear action: wipe the active conversation's messages and rotate its session id."""
    repo = store or current_repo()
    conv = _active_conversation(repo)
    if conv:
        for message in repo.list(MESSAGES, conversationId=conv["id"]):
            repo.delete(MESSAGES, message["id"])
        repo.update(
            CONVERSATIONS,
            conv["id"],
            {"sessionId": _new_session_id(), "title": DEFAULT_TITLE, "updatedAt": _iso_now(repo)},
        )
    rotate_session_id(repo)


def notes(store: Repo | None = None) -> list[dict[str, Any]]:
    repo = store or current_repo()
    return sorted(repo.list(NOTES), key=lambda n: n.get("createdAt") or "")


def add_note(text: str, store: Repo | None = None) -> dict[str, Any]:
    repo = store or current_repo()
    return repo.insert(NOTES, {"text": text.strip()[:1000], "createdAt": _now(repo).isoformat(timespec="seconds")})


# ---------------------------------------------------------------- Agent Engine sessions


def current_session_id(store: Repo | None = None) -> str:
    """Stable Agent Engine X-Session-ID used by non-conversation structured tasks."""
    repo = store or current_repo()
    rows = repo.list(SESSIONS)
    if rows and rows[0].get("sessionId"):
        return str(rows[0]["sessionId"])
    sid = _new_session_id()
    repo.upsert_by(SESSIONS, {}, {"sessionId": sid})
    return sid


def rotate_session_id(store: Repo | None = None) -> str:
    """Start a fresh utility Agent Engine session."""
    repo = store or current_repo()
    sid = _new_session_id()
    repo.upsert_by(SESSIONS, {}, {"sessionId": sid})
    return sid
