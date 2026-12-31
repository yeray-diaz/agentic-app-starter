"""Agent chat + structured JSON task orchestration — proxied to the Atlas Agent Engine agent.

FastAPI keeps ownership of auth, tenancy, workspace state and tools; Agent Engine owns the LLM +
LangGraph reasoning loop, the session checkpointer and long-term memory. Conversation turns are
also archived here for the UI, and every user gets a stable Agent Engine X-Session-ID; clearing
the conversation rotates that session.

Generic task pattern:
  - `chat`    → free-form reply after an optional tool loop (task="chat")
  - `summary` → structured JSON task (task="summary") parsed + validated by FastAPI
  - insight   → structured JSON task (task="insight") with per-user caching (see insight.py)
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from typing import Any, Iterator

from ...clock import clock
from ...errors import Conflict, ServiceUnavailable, ValidationError
from ...repository import Repo, current_repo
from . import memory_service
from .context import context
from .engine import agent_engine, agent_engine_config, ensure_configured
from .memory import _store_message, current_session_id, get_conversation, history, open_conversation
from .remote import build_payload

MAX_REPLY_JSON_CHARS = 8000


def parse_json_object(raw: str) -> dict[str, Any]:
    """Parse a JSON object from a model reply, tolerating ```json fences and surrounding prose."""
    text = (raw or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object in response")
    data = json.loads(text[start : end + 1][:MAX_REPLY_JSON_CHARS])
    if not isinstance(data, dict):
        raise ValueError("response JSON is not an object")
    return data


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def chat(
    message: str,
    insight_context: str | None = None,
    store: Repo | None = None,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    repo = store or current_repo()
    text = (message or "").strip()
    if not text:
        raise ValidationError("Message is required")
    if len(text) > 4000:
        raise ValidationError("Message is too long (4000 characters max)")
    ensure_configured()
    if conversation_id:
        conv = get_conversation(conversation_id, repo)
        if conv.get("closedAt"):
            raise Conflict("Conversation is closed")
    else:
        conv = open_conversation(repo, create=True)
        assert conv is not None
        conversation_id = conv["id"]
    session_id = str(conv.get("sessionId") or current_session_id(repo))
    user_turn = _store_message("user", text, repo, conversation_id=conversation_id)
    turn_id = str(user_turn.get("id") or uuid.uuid4().hex)
    # Long-term memory is owned by FastAPI (hosted Memory SDK, explicit per-user scope);
    # retrieved context travels in the invoke payload and turns are recorded for extraction.
    memory_context = memory_service.build_context(text, session_id=session_id)
    memory_service.record_turn("user", text, session_id=session_id, idempotency_key=f"{session_id}:{turn_id}:user")
    agent_message = text
    if insight_context and insight_context.strip():
        agent_message = (
            "Proactive insight currently shown to the user in the app:\n"
            f"{insight_context.strip()[:1200]}\n\n"
            f"User reply: {text}"
        )
    payload = build_payload(
        agent_message,
        task="chat",
        snapshot=context(clock.now(repo), repo),
        session_id=session_id,
        turn_id=turn_id,
        memory_context=memory_context,
        conversation_id=conversation_id,
    )
    reply = agent_engine.invoke(payload, session_id=session_id)
    _store_message("assistant", reply, repo, conversation_id=conversation_id)
    memory_service.record_turn("assistant", reply, session_id=session_id, idempotency_key=f"{session_id}:{turn_id}:assistant")
    return {"reply": reply, "mode": "llm"}


def chat_stream(
    message: str,
    insight_context: str | None = None,
    store: Repo | None = None,
    conversation_id: str | None = None,
) -> Iterator[dict[str, Any]]:
    """Stream a chat turn as delta/done/error events while archiving the final turn."""
    repo = store or current_repo()
    text = (message or "").strip()
    if not text:
        raise ValidationError("Message is required")
    if len(text) > 4000:
        raise ValidationError("Message is too long (4000 characters max)")
    ensure_configured()
    if conversation_id:
        conv = get_conversation(conversation_id, repo)
        if conv.get("closedAt"):
            raise Conflict("Conversation is closed")
    else:
        conv = open_conversation(repo, create=True)
        assert conv is not None
        conversation_id = conv["id"]
    session_id = str(conv.get("sessionId") or current_session_id(repo))
    user_turn = _store_message("user", text, repo, conversation_id=conversation_id)
    turn_id = str(user_turn.get("id") or uuid.uuid4().hex)
    memory_context = memory_service.build_context(text, session_id=session_id)
    memory_service.record_turn("user", text, session_id=session_id, idempotency_key=f"{session_id}:{turn_id}:user")
    agent_message = text
    if insight_context and insight_context.strip():
        agent_message = (
            "Proactive insight currently shown to the user in the app:\n"
            f"{insight_context.strip()[:1200]}\n\n"
            f"User reply: {text}"
        )
    payload = build_payload(
        agent_message,
        task="chat",
        snapshot=context(clock.now(repo), repo),
        session_id=session_id,
        turn_id=turn_id,
        memory_context=memory_context,
        conversation_id=conversation_id,
    )

    def generate() -> Iterator[dict[str, Any]]:
        chunks: list[str] = []
        try:
            for delta in agent_engine.stream(payload, session_id=session_id):
                if not isinstance(delta, str) or not delta:
                    continue
                chunks.append(delta)
                yield {"type": "delta", "text": delta}
            reply = "".join(chunks).strip()
            if not reply:
                raise ServiceUnavailable("The agent returned an empty reply — please try again.")
            _store_message("assistant", reply, repo, conversation_id=conversation_id)
            memory_service.record_turn("assistant", reply, session_id=session_id, idempotency_key=f"{session_id}:{turn_id}:assistant")
            yield {"type": "done", "reply": reply, "conversationId": conversation_id}
        except Exception as exc:  # noqa: BLE001
            detail = str(getattr(exc, "detail", "") or "") or "The agent couldn't complete that turn — please try again."
            yield {"type": "error", "detail": detail}

    return generate()


def summary(store: Repo | None = None) -> dict[str, Any]:
    """Structured JSON task: ask the agent for a short, grounded workspace summary."""
    repo = store or current_repo()
    ensure_configured()
    session_id = current_session_id(repo)
    payload = build_payload(
        "Summarize the user's workspace for the dashboard: what is open, what is overdue or due today, "
        "and one concrete next step. Use only facts present in the workspace snapshot. "
        'Return ONLY a JSON object: {"headline": "<= 80 chars", "body": "2 short sentences, <= 70 words", '
        '"highlights": ["up to 3 short strings"]}.',
        task="summary",
        snapshot=context(clock.now(repo), repo),
        session_id=session_id,
        turn_id=uuid.uuid4().hex,
    )
    raw = agent_engine.invoke(payload, timeout=45.0, session_id=session_id)
    try:
        data = parse_json_object(raw)
        headline = str(data.get("headline") or "").strip()[:120]
        body = str(data.get("body") or "").strip()[:600]
        if not headline or not body:
            raise ValueError("summary missing headline/body")
        highlights = [str(h).strip()[:160] for h in (data.get("highlights") or []) if str(h).strip()][:3]
    except Exception as exc:  # noqa: BLE001
        raise ServiceUnavailable(f"The agent returned an invalid summary — please try again. ({exc})") from None
    return {"headline": headline, "body": body, "highlights": highlights, "generatedAt": _iso_now()}


def history_payload(store: Repo | None = None, conversation_id: str | None = None) -> list[dict[str, Any]]:
    repo = store or current_repo()
    return [
        {"role": m["role"], "text": m["text"], "ts": m.get("ts"), "id": m["id"]}
        for m in history(80, repo, conversation_id)
    ]


def status(store: Repo | None = None) -> dict[str, Any]:
    repo = store or current_repo()
    cfg = agent_engine_config()
    ctx = context(clock.now(repo), repo)
    model = (os.environ.get("STARTER_LLM_MODEL") or f"agent-engine:{cfg['workspace']}") if cfg else None
    return {
        "mode": "llm" if cfg else "unconfigured",
        "model": model,
        "name": ctx["profile"]["name"],
        "notes": len(ctx["notes"]),
    }
