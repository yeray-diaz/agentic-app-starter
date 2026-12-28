"""OpenAI-style tool schemas for the Starter agent.

Keep in sync with:
  - backend/app/services/agent/prompts.py  (same tool list for the FastAPI tool boundary)
  - backend/app/services/agent/tools.py    (tool implementations + audit)
  - evals/run.py ALL_TOOLS                 (behavioural eval harness)
An offline test asserts these names match.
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
