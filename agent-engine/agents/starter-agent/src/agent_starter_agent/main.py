"""Starter agent — Atlas Agent Engine (LangGraph SDK) workspace.

LLM + tools + memory + LangGraph:
- LangGraph agent <-> tools loop on Atlas Agent Engine, compiled with the platform checkpointer so
  every Agent Engine session keeps its conversation state across turns (X-Session-ID).
- LLM: OpenAI-compatible chat model via ChatOpenAI (LLM_API_KEY / LLM_BASE_URL / LLM_MODEL).
- Tools: executed through the authenticated FastAPI tool callback (`POST /api/agent/tool` with a
  short-lived per-invocation JWT), so tenancy, validation and the tool-call audit trail stay owned
  by the FastAPI backend.
- Memory: FastAPI owns long-term memory through the Agent Engine memory service's hosted Memory
  SDK (a service account cannot act as another user inside app-bound memory). FastAPI sends the
  retrieved per-user memory context in the invoke payload; this agent injects it into the system
  prompt. Conversation short-term state is held by the LangGraph session checkpointer.
- Tasks: `chat` (free-form, may loop through tools), `summary` and `insight` (one-shot structured
  JSON, no tools).
"""

from __future__ import annotations

import json
import logging
from typing import Any, Literal

import httpx
from agent_engine_sdk_langgraph import App
from dotenv import load_dotenv
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from agent_starter_agent.llm import build_llm
from agent_starter_agent.state import AgentState
from agent_starter_agent.system_message import build_system_prompt
from agent_starter_agent.tool_schema import TOOLS

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)-8s | %(message)s")
logger = logging.getLogger(__name__)
load_dotenv()

MAX_TOOL_ROUNDS = 8
MAX_CONTEXT_MESSAGES = 40
STRUCTURED_TASKS = ("summary", "insight")

app = App(app_name="Starter Agent", app_version="0.1.0")


def _call_backend_tool(name: str, args: dict[str, Any], endpoint: str, token: str) -> str:
    if not endpoint or not token:
        return "Tool error: tool callback is not configured on this invocation."
    try:
        r = httpx.post(
            endpoint,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json={"name": name, "args": args},
            timeout=30.0,
        )
        if r.status_code == 401:
            return "Tool error: tool authorization expired or invalid — ask the user to retry."
        r.raise_for_status()
        data = r.json()
        return str(data.get("result", ""))
    except Exception as e:  # noqa: BLE001
        logger.exception("tool callback failed for %s", name)
        return f"Tool error: {e}"


def _text_of(message: Any) -> str:
    content = getattr(message, "content", message)
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text") or ""))
        return "\n".join(parts).strip()
    return str(content or "").strip()


def _recent_messages(messages: list[Any], limit: int = MAX_CONTEXT_MESSAGES) -> list[Any]:
    """Trim model context to the most recent turns, starting on a user message boundary."""
    if len(messages) <= limit:
        return messages
    cut = len(messages) - limit
    while cut < len(messages) and not isinstance(messages[cut], HumanMessage):
        cut += 1
    return messages[cut:] if cut < len(messages) else messages[-limit:]


@app.prepare_agent_input
def prepare_input(agent_input: Any, _ctx: Any) -> dict[str, Any]:
    """Turn the invoke payload into LangGraph state (message + snapshot + memory + tool auth)."""
    payload = getattr(agent_input, "payload", None) or {}
    if not isinstance(payload, dict):
        payload = {}
    message = str(payload.get("message") or "Hello").strip()
    messages: list[Any] = []
    for item in payload.get("history") or []:
        if not isinstance(item, dict):
            continue
        role, text = item.get("role"), str(item.get("text") or "")
        if not text:
            continue
        if role == "user":
            messages.append(HumanMessage(content=text))
        elif role == "assistant":
            messages.append(AIMessage(content=text))
    messages.append(HumanMessage(content=message))
    snapshot = payload.get("snapshot") or {}
    if not isinstance(snapshot, dict):
        snapshot = {"value": snapshot}
    return {
        "messages": messages,
        "snapshot": snapshot,
        "tool_token": str(payload.get("tool_token") or ""),
        "tool_endpoint": str(payload.get("tool_endpoint") or ""),
        "task": str(payload.get("task") or "chat"),
        "memory_context": str(payload.get("memory_context") or ""),
        "tool_rounds": 0,
    }


@app.entrypoint
def build_agent() -> CompiledStateGraph:
    """Build the LangGraph agent (agent <-> tools loop with Agent Engine checkpointer)."""
    logger.info("Building Starter agent graph")
    runtime_llm = app.llm(build_llm(temperature=0.4))
    bound_llm = runtime_llm.bind_tools(TOOLS)

    def agent_node(state: AgentState) -> dict[str, Any]:
        task = state.get("task") or "chat"
        state_dict: dict[str, Any] = {"snapshot": state.get("snapshot") or {}, "task": task}
        memory_context = state.get("memory_context") or ""
        system = SystemMessage(content=build_system_prompt(state_dict, memory_context=memory_context))
        rounds = int(state.get("tool_rounds") or 0)
        # Structured tasks and the final answer after the tool-round cap are plain LLM calls.
        llm = runtime_llm if task in STRUCTURED_TASKS or rounds >= MAX_TOOL_ROUNDS else bound_llm
        messages = list(state.get("messages") or [])
        response = llm.invoke([system, *_recent_messages(messages)])

        if task in STRUCTURED_TASKS:
            # Ephemeral one-shot task session: release the sandbox immediately.
            try:
                app.finish_session()
            except Exception:  # noqa: BLE001
                pass

        return {"messages": [response]}

    def tools_node(state: AgentState) -> dict[str, Any]:
        last = state["messages"][-1]
        endpoint = state.get("tool_endpoint") or ""
        token = state.get("tool_token") or ""
        out: list[ToolMessage] = []
        for tc in getattr(last, "tool_calls", None) or []:
            name = tc.get("name") or (tc.get("function") or {}).get("name") or ""
            args = tc.get("args")
            if args is None:
                raw = (tc.get("function") or {}).get("arguments") or "{}"
                try:
                    args = json.loads(raw) if isinstance(raw, str) else raw
                except Exception:  # noqa: BLE001
                    args = {}
            tool_args = args if isinstance(args, dict) else {}
            result = _call_backend_tool(name, tool_args, endpoint, token)
            out.append(ToolMessage(content=result, tool_call_id=tc.get("id") or name, name=name))
        return {
            "messages": out,
            "tool_rounds": int(state.get("tool_rounds") or 0) + 1,
        }

    def should_continue(state: AgentState) -> Literal["tools", "end"]:
        last = state["messages"][-1]
        if (
            getattr(last, "tool_calls", None)
            and int(state.get("tool_rounds") or 0) < MAX_TOOL_ROUNDS
            and state.get("task") == "chat"
        ):
            return "tools"
        return "end"

    builder = StateGraph(AgentState)
    builder.add_node("agent", agent_node)
    builder.add_node("tools", tools_node)
    builder.add_edge(START, "agent")
    builder.add_conditional_edges("agent", should_continue, {"tools": "tools", "end": END})
    builder.add_edge("tools", "agent")
    return builder.compile(checkpointer=app.checkpointer())


def main() -> None:
    """Run the Starter agent."""
    app.run()


if __name__ == "__main__":
    main()
