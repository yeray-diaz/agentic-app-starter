"""Agent routes: chat, structured JSON tasks, history and the authenticated tool callback.

The tool callback (`POST /api/agent/tool`) is called by Atlas Agent Engine, never directly by the
browser. Agent Engine never receives database credentials: FastAPI signs a short-lived HS256 JWT
per invocation (sub = user id, scope = agent_tool, 15 min); the agent sends it with each tool
call here, and this endpoint verifies it and executes the tool inside the user's tenant context —
preserving tenant scoping, validation and the `agent_tool_calls` audit trail.
"""

from __future__ import annotations

import json
from typing import Any, Iterator

import jwt
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from ..dependencies import AgentUseCasesDep, RepoDep, require_principal
from ..models import AgentChatOut, AgentConversation, AgentInsight, AgentMessage, AgentStatus, AgentSummary, OkResponse
from ..repository import reset_current_repo, set_current_repo
from ..services.agent.remote import tool_secret
from ..services.agent.tools import run_tool
from ..tenancy import reset_auth_mode, run_as, set_auth_mode

# Authenticated user-facing routes (router-level principal). The Agent Engine tool callback lives
# on a separate router below because it authenticates with the short-lived HS256 tool JWT instead
# of a user session.
router = APIRouter(prefix="/api/agent", tags=["agent"], dependencies=[Depends(require_principal)])
tool_router = APIRouter(prefix="/api/agent", tags=["agent"])


class AgentToolIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    args: dict[str, Any] = Field(default_factory=dict)


class ChatIn(BaseModel):
    message: str = Field(default="", max_length=4000)
    # The proactive insight card currently shown in the UI, so short replies ("yes, do that")
    # land in context.
    insightContext: str | None = Field(default=None, max_length=1200)
    conversationId: str | None = Field(default=None, max_length=64)


class ConversationIn(BaseModel):
    title: str | None = Field(default=None, max_length=120)


@tool_router.post("/tool")
def call_agent_tool(body: AgentToolIn, request: Request, store: RepoDep) -> dict:
    secret = tool_secret()
    if not secret:
        raise HTTPException(status_code=503, detail="Agent tool authorization is not configured")
    raw = request.headers.get("authorization", "")
    token = raw[7:] if raw.lower().startswith("bearer ") else ""
    if not token:
        raise HTTPException(status_code=401, detail="Missing tool authorization")
    try:
        claims = jwt.decode(token, secret, algorithms=["HS256"])
    except Exception:  # noqa: BLE001
        raise HTTPException(status_code=401, detail="Invalid or expired tool authorization") from None
    if claims.get("scope") != "agent_tool" or not claims.get("sub"):
        raise HTTPException(status_code=401, detail="Invalid tool scope")
    mode_token = set_auth_mode("agent")
    repo_token = set_current_repo(store)
    try:
        with run_as(str(claims["sub"])):
            result = run_tool(body.name, body.args, store)
    finally:
        reset_current_repo(repo_token)
        reset_auth_mode(mode_token)
    return {"result": result}


def _sse(events: Iterator[dict]) -> Iterator[str]:
    for event in events:
        yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


# ---------------------------------------------------------------- chat + structured tasks


@router.post("/chat", response_model=AgentChatOut)
def agent_chat(body: ChatIn, agent: AgentUseCasesDep) -> dict:
    return agent.chat(body.message, insight_context=body.insightContext, conversation_id=body.conversationId)


@router.post("/chat/stream")
def agent_chat_stream(body: ChatIn, agent: AgentUseCasesDep) -> StreamingResponse:
    events = agent.chat_stream(body.message, insight_context=body.insightContext, conversation_id=body.conversationId)
    return StreamingResponse(
        _sse(events),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


@router.post("/summary", response_model=AgentSummary)
def agent_summary(agent: AgentUseCasesDep) -> dict:
    """Structured JSON task: a short, grounded workspace summary."""
    return agent.summary()


@router.get("/insight", response_model=AgentInsight)
def agent_insight(
    agent: AgentUseCasesDep,
    surface: str = Query("dashboard"),
    entityId: str | None = Query(None, max_length=64),
    date: str | None = Query(None, max_length=32),
) -> dict:
    """Proactive insight for the current screen (dashboard/items/settings)."""
    return agent.insight(surface, entityId, date)


@router.get("/history", response_model=list[AgentMessage])
def agent_history(agent: AgentUseCasesDep, conversationId: str | None = Query(None, max_length=64)) -> list[dict]:
    return agent.history(conversation_id=conversationId)


@router.delete("/history", response_model=OkResponse)
def agent_clear_history(agent: AgentUseCasesDep) -> dict:
    agent.clear_history()
    return {"ok": True}


@router.get("/conversations", response_model=list[AgentConversation])
def agent_conversations(agent: AgentUseCasesDep) -> list[dict]:
    return agent.conversations()


@router.post("/conversations", response_model=AgentConversation)
def agent_create_conversation(agent: AgentUseCasesDep, body: ConversationIn | None = None) -> dict:
    return agent.create_conversation(body.title if body else None)


@router.get("/conversations/{conversation_id}/messages", response_model=list[AgentMessage])
def agent_conversation_messages(conversation_id: str, agent: AgentUseCasesDep) -> list[dict]:
    return agent.history(conversation_id=conversation_id)


@router.post("/conversations/{conversation_id}/close", response_model=AgentConversation)
def agent_close_conversation(conversation_id: str, agent: AgentUseCasesDep) -> dict:
    return agent.close_conversation(conversation_id)


@router.delete("/conversations/{conversation_id}", response_model=OkResponse)
def agent_delete_conversation(conversation_id: str, agent: AgentUseCasesDep) -> dict:
    agent.delete_conversation(conversation_id)
    return {"ok": True}


@router.get("/status", response_model=AgentStatus)
def agent_status(agent: AgentUseCasesDep) -> dict:
    return agent.status()


@router.get("/tool-calls")
def agent_tool_calls(agent: AgentUseCasesDep, limit: int = Query(50, ge=1, le=200)) -> list[dict]:
    """Tenant-scoped audit trail of actions the agent has taken in this workspace."""
    return agent.tool_calls(limit)


@router.get("/snapshot")
def agent_snapshot(agent: AgentUseCasesDep) -> dict:
    return agent.snapshot()
