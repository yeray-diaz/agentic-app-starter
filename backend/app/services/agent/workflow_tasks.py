"""Shared structured-task invoke helper for multi-step agent workflows.

Workflows invoke the Atlas Agent Engine workspace (or the app's direct LLM fallback, where
configured) as a one-shot structured JSON task. They get a fresh workflow session id, recalled
long-term memory context and the current workspace snapshot. The app validates the returned JSON
and turns it into an approval-gated proposal.
"""

from __future__ import annotations

import uuid
from typing import Any

from . import memory_service
from .engine import agent_engine, ensure_configured
from .remote import build_payload


def invoke_structured_task(
    task: str,
    request_message: str,
    snapshot: dict[str, Any],
    *,
    timeout: float = 60.0,
    session_id: str | None = None,
    include_memory: bool = True,
) -> str:
    """Invoke an agent structured task and return its raw reply (validated by the caller)."""
    ensure_configured()
    sid = session_id or f"workflow-{uuid.uuid4().hex[:20]}"
    memory_context = ""
    if include_memory and memory_service.configured():
        memory_context = memory_service.build_context(request_message, session_id=sid)
    payload = build_payload(
        request_message,
        task=task,
        snapshot=snapshot,
        session_id=sid,
        turn_id=uuid.uuid4().hex,
        memory_context=memory_context,
    )
    return agent_engine.invoke(payload, timeout=timeout, session_id=sid)


__all__ = ["invoke_structured_task"]
