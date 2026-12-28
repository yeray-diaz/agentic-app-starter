"""OpenAI-style tool schemas for the agent.

Keep the tool list small and generic: two example domain tools (`list_items`, `create_item`)
plus `remember` for durable per-user memory. The same names must exist in the Agent Engine
agent's `tool_schema.py` and in `tools.run_tool` — an offline test asserts they match.

Add domain tools here and in `tools.py`, then mirror them in
`agent-engine/agents/starter-agent/src/agent_starter_agent/tool_schema.py`.
"""

from __future__ import annotations

from typing import Any


def _tool(name: str, description: str, properties: dict[str, Any] | None = None, required: list[str] | None = None) -> dict[str, Any]:
    params: dict[str, Any] = {"type": "object", "properties": properties or {}}
    if required:
        params["required"] = required
    return {"type": "function", "function": {"name": name, "description": description, "parameters": params}}


_STR = {"type": "string"}
_DAY = {"type": "string", "description": "YYYY-MM-DD"}

TOOLS = [
    _tool(
        "list_items",
        "List the user's workspace items (id, title, status, due date, priority). Optionally filter by status.",
        {"status": {"type": "string", "enum": ["open", "done"]}},
    ),
    _tool(
        "create_item",
        "Create a new item in the user's workspace. Use this when the user asks to add, remember or track something.",
        {
            "title": _STR,
            "notes": _STR,
            "dueDate": _DAY,
            "priority": {"type": "integer", "minimum": 1, "maximum": 3, "description": "1=high, 2=normal, 3=low"},
        },
        ["title"],
    ),
    _tool("remember", "Store a durable personal fact or preference about the user for future conversations.", {"text": _STR}, ["text"]),
]

TOOL_NAMES = [t["function"]["name"] for t in TOOLS]
