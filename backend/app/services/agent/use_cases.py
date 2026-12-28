"""Injectable agent use cases (thin application-service facade over the agent package)."""

from __future__ import annotations

from typing import Any

from ...clock import Clock
from ...repository import Repo
from .audit import tool_calls as _tool_calls
from .chat import chat as _chat, history_payload as _history_payload, status as _status, summary as _summary
from .context import context
from .insight import surface_insight
from .memory import clear_history


class AgentUseCases:
    def __init__(self, repo: Repo, clock: Clock) -> None:
        self.repo = repo
        self.clock = clock

    def chat(self, message: str, insight_context: str | None = None) -> dict[str, Any]:
        return _chat(message, insight_context=insight_context, store=self.repo)

    def summary(self) -> dict[str, Any]:
        return _summary(store=self.repo)

    def history(self) -> list[dict[str, Any]]:
        return _history_payload(store=self.repo)

    def clear_history(self) -> None:
        clear_history(self.repo)

    def status(self) -> dict[str, Any]:
        return _status(store=self.repo)

    def insight(self, surface: str = "dashboard", entity_id: str | None = None, day: str | None = None) -> dict[str, Any]:
        return surface_insight(surface, entity_id, day, now=self.clock.now(self.repo), store=self.repo)

    def tool_calls(self, limit: int = 50) -> list[dict[str, Any]]:
        return _tool_calls(limit, store=self.repo)

    def snapshot(self) -> dict[str, Any]:
        return context(self.clock.now(self.repo), self.repo)
