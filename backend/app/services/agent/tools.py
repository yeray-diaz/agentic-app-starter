"""Agent tools — the agent's complete read/write surface over the starter workspace.

Every tool executes inside the caller's tenant context (set by the `/api/agent/tool` route from
the verified JWT `sub`), goes through the same application use cases as the UI, and is recorded
in the tenant-scoped `agent_tool_calls` audit trail.

Two generic example tools (`list_items`, `create_item`) plus `remember` (durable memory) are
included. Replace/extend them with your domain tools; keep `prompts.TOOLS`,
`agent-engine/.../tool_schema.py` and this module in sync.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import ValidationError as PydanticValidationError

from ...clock import clock
from ...errors import DomainError
from ...models import ItemIn, ItemUpdate
from ...repository import Repo, current_repo
from ..items import ItemUseCases
from . import memory_service
from .audit import record_tool_call
from .context import context
from .memory import add_note
from .prompts import TOOL_NAMES, TOOLS

__all__ = ["TOOLS", "TOOL_NAMES", "run_tool"]


def _list_items(args: dict[str, Any], store: Repo) -> tuple[str, bool]:
    status = str(args.get("status") or "").strip().lower()
    if status not in ("", "open", "done"):
        return "Tool error: status must be 'open' or 'done'.", False
    rows = ItemUseCases(store, clock).list(status or None)
    items = [
        {"id": r["id"], "title": r.get("title"), "status": r.get("status"), "dueDate": r.get("dueDate"), "priority": r.get("priority")}
        for r in rows[:50]
    ]
    return json.dumps({"count": len(items), "items": items}, default=str), True


def _create_item(args: dict[str, Any], store: Repo) -> tuple[str, bool]:
    payload: dict[str, Any] = {"title": args.get("title", "")}
    for key in ("notes", "dueDate", "priority"):
        if args.get(key) not in (None, ""):
            payload[key] = args[key]
    try:
        body = ItemIn(**payload)
    except PydanticValidationError as exc:
        first = exc.errors()[0]
        field = ".".join(str(p) for p in first.get("loc", ())) or "input"
        return f"Tool error: {field}: {first.get('msg', 'invalid value')}", False
    row = ItemUseCases(store, clock).create(body)
    return f"Created item '{row['title']}' (id {row['id']}).", True


def _remember(args: dict[str, Any], store: Repo) -> tuple[str, bool]:
    text = str(args.get("text") or "").strip()
    if not text:
        return "Tool error: text is required.", False
    add_note(text, store)
    memory_service.save_fact(text)
    return "Noted — I'll remember that.", True


def _execute_tool(name: str, args: dict[str, Any], store: Repo) -> tuple[str, bool]:
    if name == "list_items":
        return _list_items(args, store)
    if name == "create_item":
        return _create_item(args, store)
    if name == "remember":
        return _remember(args, store)
    return f"Unknown tool: {name}", False


def run_tool(name: str, args: dict[str, Any], store: Repo | None = None) -> str:
    """Execute an agent tool, record an audit row and return a human/JSON string result."""
    repo = store or current_repo()
    tool_args = args if isinstance(args, dict) else {}
    try:
        _ = context(store=repo)  # proves the tenant context is live before any mutation
        result, ok = _execute_tool(name, tool_args, repo)
    except DomainError as e:
        result, ok = f"Tool error: {e.detail}", False
    except Exception as e:  # noqa: BLE001
        result, ok = f"Tool error: {e}", False
    text = result if isinstance(result, str) else json.dumps(result, default=str)
    record_tool_call(name, tool_args, ok=ok, result=text, error="" if ok else text, store=repo)
    return text


# Referenced so linters keep the import (ItemUpdate documents the partial-update use case).
_ = ItemUpdate
