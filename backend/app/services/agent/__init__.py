"""Generic agent plumbing — Atlas Agent Engine LangGraph agent + FastAPI tool boundary.

chat/summary/insight proxy to Agent Engine; tools.py executes the example workspace tools (called
back from Agent Engine with a short-lived per-invocation HS256 JWT) and records the audit trail;
memory.py persists conversation and notes per user/session; context.py builds the tenant-scoped
workspace snapshot supplied to the agent.

Keep this package domain-agnostic: add domain tools in tools.py + prompts.py and extend
context.py; keep auth, tenancy, validation and persistence here in FastAPI.
"""

from .chat import history_payload, status, summary
from .context import context
from .engine import agent_engine, agent_engine_config, configured
from .insight import surface_insight
from .memory import add_note, clear_history, history, notes
from .tools import TOOL_NAMES, TOOLS, run_tool

__all__ = [
    "add_note",
    "agent_engine",
    "agent_engine_config",
    "clear_history",
    "configured",
    "context",
    "history",
    "history_payload",
    "notes",
    "run_tool",
    "status",
    "summary",
    "surface_insight",
    "TOOL_NAMES",
    "TOOLS",
]
