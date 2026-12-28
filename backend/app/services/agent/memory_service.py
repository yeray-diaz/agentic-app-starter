"""Long-term per-user memory on the Atlas Agent Engine memory service.

The Agent Engine agent runs under a project service account, and app-bound memory in an agent
invocation is restricted to the executing principal (a service account cannot act as another
user). The documented multi-user pattern is the hosted Memory SDK called by the application
server with its service-account token and an explicit end-user ``user_id`` per operation.
FastAPI therefore owns all memory I/O:

- recall: ``build_context`` for the current user's message → passed to Agent Engine in the invoke
  payload and injected into the system prompt;
- short-term memory: ``record_turn`` for user/assistant turns (background extraction distils
  durable memories per user);
- durable notes: the ``remember`` tool also saves a semantic memory for the user.

Everything is best-effort: if the memory service is unconfigured or unavailable the agent keeps
answering without memory. Every operation is scoped by the explicit end-user id passed to the
SDK — never rely on the service account's identity for tenant isolation.
"""

from __future__ import annotations

import hashlib
import logging
import os
from typing import Any

from ...tenancy import current_user_id
from .engine import agent_engine, agent_engine_config

log = logging.getLogger("starter.agent.memory")

MEMORY_MAX_TOKENS = 1500
SOURCE = "agentic-app-starter"


def configured() -> bool:
    raw = os.environ.get("STARTER_AGENT_ENGINE_MEMORY", "1").strip().lower()
    if raw in ("0", "false", "no", "off"):
        return False
    return agent_engine_config() is not None


def _bound_memory(user_id: str, session_id: str | None = None) -> tuple[Any, Any] | None:
    """Return (client, bound handle) scoped to the end user; caller closes client."""
    if not configured() or not user_id:
        return None
    cfg = agent_engine_config()
    token = agent_engine.access_token() if cfg else None
    if not cfg or not token:
        return None
    try:
        from agent_engine_sdk_memory import Memory, MemoryRequestContext
    except ImportError:
        log.warning("agent-engine-sdk-memory is not installed — long-term memory disabled")
        return None

    client = None
    try:
        client = Memory(
            service_account_token=token,
            project_id=cfg["project"],
            base_url=cfg["base"],
        )
        if session_id:
            handle = client.bind(MemoryRequestContext(user_id=user_id, session_id=session_id))
        else:
            handle = client.bind(MemoryRequestContext(user_id=user_id))
    except Exception as exc:  # noqa: BLE001 — memory is best-effort
        log.warning("Agent Engine memory client unavailable: %s", exc)
        if client is not None:
            _close(client)
        return None
    return client, handle


def _close(client: Any) -> None:
    close = getattr(client, "close", None)
    if callable(close):
        try:
            close()
        except Exception:  # noqa: BLE001
            pass


def _format_context(ctx: Any) -> str:
    if isinstance(ctx, str):
        return ctx.strip()
    formatted = getattr(ctx, "formatted_context", None)
    if isinstance(formatted, str):
        return formatted.strip()
    if isinstance(formatted, list):
        parts: list[str] = []
        for item in formatted:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                parts.append(str(item.get("text") or item.get("content") or ""))
        return "\n".join(p.strip() for p in parts if p.strip()).strip()
    return ""


def _label_for(user_id: str, text: str) -> str:
    """Per-user label so semantic upserts never collide across users."""
    digest = hashlib.sha1(f"{user_id}:{text}".encode("utf-8")).hexdigest()[:12]
    return f"note-{digest}"


def build_context(
    query: str,
    *,
    session_id: str | None = None,
    user_id: str | None = None,
    max_tokens: int = MEMORY_MAX_TOKENS,
) -> str:
    """Retrieve relevant long-term memory for the user (semantic + episodic)."""
    uid = user_id or current_user_id()
    query = (query or "").strip()
    if not uid or not query or not session_id:
        return ""
    bound = _bound_memory(uid, session_id)
    if bound is None:
        return ""
    client, handle = bound
    try:
        ctx = handle.build_context(query=query[:1000], user_id=uid, max_tokens=max_tokens)
        return _format_context(ctx)[:4000]
    except Exception as exc:  # noqa: BLE001
        log.warning("Agent Engine memory recall failed: %s", exc)
        return ""
    finally:
        _close(client)


def record_turn(
    role: str,
    text: str,
    *,
    session_id: str,
    idempotency_key: str,
    user_id: str | None = None,
) -> None:
    """Record a conversation turn under the end-user's memory scope for extraction."""
    uid = user_id or current_user_id()
    text = (text or "").strip()
    if not uid or not text or not session_id:
        return
    bound = _bound_memory(uid, session_id)
    if bound is None:
        return
    client, handle = bound
    try:
        handle.record_turn(
            role=role,
            content=text[:8000],
            session_id=session_id,
            idempotency_key=idempotency_key,
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("Agent Engine memory record_turn (%s) failed: %s", role, exc)
    finally:
        _close(client)


def save_fact(text: str, *, label: str | None = None, user_id: str | None = None) -> bool:
    """Save a durable semantic memory for the user (used by the `remember` tool)."""
    uid = user_id or current_user_id()
    text = (text or "").strip()
    if not uid or not text:
        return False
    bound = _bound_memory(uid)
    if bound is None:
        return False
    client, handle = bound
    try:
        result = handle.save_semantic(
            text=text[:1000],
            label=label or _label_for(uid, text),
            user_id=uid,
            source=SOURCE,
            metadata={"type": "agent_note"},
        )
        return bool(getattr(result, "acknowledged", True))
    except Exception as exc:  # noqa: BLE001
        log.warning("Agent Engine memory save_fact failed: %s", exc)
        return False
    finally:
        _close(client)
