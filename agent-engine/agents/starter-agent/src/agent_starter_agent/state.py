"""LangGraph state for the Starter Agent Engine agent."""

from __future__ import annotations

from typing import Annotated, Any, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    snapshot: dict[str, Any]
    tool_token: str
    tool_endpoint: str
    task: str
    memory_context: str
    tool_rounds: int
