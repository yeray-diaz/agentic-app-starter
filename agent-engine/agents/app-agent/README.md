# Starter agent — Atlas Agent Engine workspace

Generic agent on **MongoDB Atlas Agent Engine** (Public Preview), built with the **Agent Engine
LangGraph SDK** (`agent-engine-sdk-langgraph`).

- LangGraph `agent ↔ tools` loop with `app.checkpointer()` (durable sessions per `X-Session-ID`).
- Three example tools — `list_items`, `create_item`, `remember` — all executed by FastAPI via
  `POST /api/agent/tool` with a short-lived per-invocation HS256 JWT; FastAPI owns auth, tenancy,
  validation, workspace state and the audit trail.
- LLM: any OpenAI-compatible chat model via workspace secrets `LLM_API_KEY`, `LLM_BASE_URL`,
  `LLM_MODEL` (defaults in `env.example`).
- Structured tasks (`summary`, `insight`) are one-shot, no-tool invocations whose JSON reply is
  validated by FastAPI; `chat` may loop through tools.
- Long-term memory: the Agent Engine memory service from `../../project-config.yaml`; FastAPI calls
  it via the hosted `agent-engine-sdk-memory` SDK with explicit per-user scoping and sends the
  retrieved context in the invoke payload (`memory_context`). App-bound `features.memory` stays off.
- No deterministic fallback exists: unconfigured or unavailable → FastAPI returns `503`.

## Commands (run from this directory)

```sh
agentengine agent validate
agentengine memory status
agentengine memory configure     # uploads the memory section from ../../project-config.yaml
agentengine build && agentengine deploy
agentengine workspace sessions list
```

Secrets are project/workspace-scoped in the platform (`MONGODB_URI`, `VOYAGE_API_KEY`, `LLM_API_KEY`
for the memory service; `LLM_*` at workspace scope for the agent). `.env` and `.agentengine/` are
gitignored; never commit secrets. See the repository `README.md` and `docs/customization.md`.
