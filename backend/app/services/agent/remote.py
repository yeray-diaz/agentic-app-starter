"""Per-request payload + tool authorization for Atlas Agent Engine invocations.

FastAPI signs a short-lived HS256 JWT per invocation (`sub` = user id, `scope` = agent_tool,
15 min). Agent Engine never receives database credentials; it sends the JWT back with each tool
call to `POST /api/agent/tool`, which verifies it and executes the tool inside the user's tenant
context.
"""

from __future__ import annotations

import os
import time
import uuid
from typing import Any

import jwt

from ...errors import ServiceUnavailable
from ...tenancy import current_user_id

TOOL_TOKEN_TTL_SECONDS = 900


def tool_secret() -> str:
    return os.environ.get("STARTER_AGENT_TOOL_SECRET", "").strip()


def tool_endpoint() -> str:
    explicit = os.environ.get("STARTER_AGENT_TOOL_ENDPOINT", "").strip()
    if explicit:
        return explicit
    app_url = (os.environ.get("STARTER_APP_URL") or "http://localhost:8080").rstrip("/")
    return f"{app_url}/api/agent/tool"


def tool_token() -> str:
    secret = tool_secret()
    if not secret:
        raise ServiceUnavailable("Agent tool authorization is not configured on the server.")
    now = int(time.time())
    return jwt.encode(
        {"sub": current_user_id(), "scope": "agent_tool", "iat": now, "exp": now + TOOL_TOKEN_TTL_SECONDS, "jti": uuid.uuid4().hex},
        secret,
        algorithm="HS256",
    )


def build_payload(
    message: str,
    *,
    task: str = "chat",
    snapshot: dict[str, Any],
    session_id: str | None = None,
    turn_id: str | None = None,
    memory_context: str = "",
    history_items: list[dict[str, str]] | None = None,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    # Conversation state lives in the Agent Engine session checkpointer and per-user memory;
    # the backend only supplies ids + the fresh workspace snapshot.
    return {
        "message": message,
        "task": task,
        "snapshot": snapshot,
        "history": history_items or [],
        "tool_token": tool_token(),
        "tool_endpoint": tool_endpoint(),
        # The invoke gateway strips reserved top-level fields (`user_id`, `session_id`,
        # `message`, `resume_map`), so end-user/session ids travel as custom fields.
        "app_user_id": current_user_id(),
        "app_session_id": session_id or "",
        "app_conversation_id": conversation_id or "",
        "turn_id": turn_id or "",
        "memory_context": memory_context,
    }
