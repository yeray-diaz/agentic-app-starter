# Starter agent — Atlas Agent Engine LangGraph project

Two-level Atlas Agent Engine project layout:

- `project-config.yaml` — project-scoped memory configuration (Voyage embeddings + extraction LLM).
- `agents/starter-agent/` — the LangGraph agent workspace (`agent.yaml`, `src/agent_starter_agent/`):
  - LLM + 3 generic example tools (`list_items`, `create_item`, `remember`) + LangGraph on Atlas Agent Engine.
  - Tools call back to FastAPI `POST /api/agent/tool` with a short-lived per-invocation HS256 JWT; FastAPI owns auth, tenancy, state and the audit trail.
  - Sessions: FastAPI sends a stable `X-Session-ID` per user; the LangGraph checkpointer + platform session state preserve conversation turns; "Clear conversation" rotates the session id.
  - Memory: the memory service is configured in `../project-config.yaml` and consumed by FastAPI through the hosted `agent-engine-sdk-memory` SDK with explicit per-user `user_id`/`session_id` scoping. App-bound `features.memory` is `false`: FastAPI invokes as a service account, and app-bound memory writes cannot target another user. FastAPI retrieves memory and sends it in the invoke payload (`memory_context`).
  - Conversation history is also archived by FastAPI in `agent_messages` and notes in `agent_notes`.

## Tasks handled by the agent (`payload.task`)

| task      | Expected reply | Used by |
|-----------|----------------|---------|
| `chat`    | free-form text after an optional tool loop | `POST /api/agent/chat` |
| `summary` | JSON `{headline, body, highlights[]}` | `POST /api/agent/summary` |
| `insight` | JSON `{title, message, tone, chips[]}` | `GET /api/agent/insight` |

## Commands (run from `agents/starter-agent/`)

```sh
agentengine agent validate
agentengine memory status
# Project + workspace secrets (set once; values come from your own accounts):
agentengine secret set VOYAGE_API_KEY --project-scope
agentengine secret set LLM_API_KEY --scope workspace
agentengine secret set LLM_BASE_URL --scope workspace   # e.g. https://api.openai.com/v1 or https://openrouter.ai/api/v1
agentengine secret set LLM_MODEL --scope workspace      # e.g. gpt-4o-mini
# Point memory at your project id (the long hex id shown in the Atlas/Agent Engine console):
agentengine memory configure --context <your-agent-engine-project-id> && agentengine memory apply
agentengine build && agentengine deploy
```

Then configure the backend with the project id, workspace id and a service-account client id/secret
(`STARTER_AGENT_ENGINE_*`), a random `STARTER_AGENT_TOOL_SECRET`, and `STARTER_APP_URL` so tool
callbacks reach `POST /api/agent/tool`. `.env` and `.agentengine/` are gitignored; never commit secrets.

## Changing the tools

1. Edit `src/agent_starter_agent/tool_schema.py` (`TOOLS`).
2. Implement the same names in `backend/app/services/agent/tools.py` (and declare them in
   `backend/app/services/agent/prompts.py`).
3. Keep `SYSTEM_PROMPT` in `system_message.py` in sync with what the tools do.
4. `python -m pytest evals/test_runner.py agent-engine/tests` (offline) asserts the schemas match.
