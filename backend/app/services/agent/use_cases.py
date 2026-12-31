"""Injectable agent use cases (thin application-service facade over the agent package)."""

from __future__ import annotations

from typing import Any

from ...clock import Clock
from ...repository import Repo
from .audit import tool_calls as _tool_calls
from .chat import chat as _chat, chat_stream as _chat_stream, history_payload as _history_payload, status as _status, summary as _summary
from .context import context
from .insight import surface_insight
from .memory import (
    clear_history,
    close_conversation as _close_conversation,
    create_conversation as _create_conversation,
    delete_conversation as _delete_conversation,
    list_conversations,
)


class AgentUseCases:
    def __init__(self, repo: Repo, clock: Clock) -> None:
        self.repo = repo
        self.clock = clock

    def chat(self, message: str, insight_context: str | None = None, conversation_id: str | None = None) -> dict[str, Any]:
        return _chat(message, insight_context=insight_context, store=self.repo, conversation_id=conversation_id)

    def chat_stream(self, message: str, insight_context: str | None = None, conversation_id: str | None = None):
        return _chat_stream(message, insight_context=insight_context, store=self.repo, conversation_id=conversation_id)

    def summary(self) -> dict[str, Any]:
        return _summary(store=self.repo)

    def history(self, conversation_id: str | None = None) -> list[dict[str, Any]]:
        return _history_payload(store=self.repo, conversation_id=conversation_id)

    def clear_history(self) -> None:
        clear_history(self.repo)

    def conversations(self) -> list[dict[str, Any]]:
        return list_conversations(self.repo)

    def create_conversation(self, title: str | None = None) -> dict[str, Any]:
        return _create_conversation(title, self.repo)

    def close_conversation(self, conversation_id: str) -> dict[str, Any]:
        return _close_conversation(conversation_id, self.repo)

    def delete_conversation(self, conversation_id: str) -> None:
        _delete_conversation(conversation_id, self.repo)

    def status(self) -> dict[str, Any]:
        return _status(store=self.repo)

    def insight(self, surface: str = "dashboard", entity_id: str | None = None, day: str | None = None) -> dict[str, Any]:
        return surface_insight(surface, entity_id, day, now=self.clock.now(self.repo), store=self.repo)

    def tool_calls(self, limit: int = 50) -> list[dict[str, Any]]:
        return _tool_calls(limit, store=self.repo)

    def snapshot(self) -> dict[str, Any]:
        return context(self.clock.now(self.repo), self.repo)
