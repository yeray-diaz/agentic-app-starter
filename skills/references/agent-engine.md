# Atlas Agent Engine runbook

The agent is optional: without `PREFIX_AGENT_ENGINE_*` the rest of the app works and the agent
endpoints return `503`. Replace `PREFIX_` with your env prefix and `<domain>` with your host.
The workspace keeps its generic name (`agents/app-agent`, module `agent_app`).

## Layout

```
agent-engine/
  project-config.yaml                memory service config (Voyage embeddings, extraction LLM, capacity)
  agents/app-agent/
    agent.yaml                       workspace manifest: entrypoint, features, scaling, sandboxes, egress
    pyproject.toml                   agent-engine-sdk-langgraph + langchain-openai + langgraph
    env.example / dev.yaml / uv.toml / .agentengineignore / .gitignore / README.md
    src/agent_app/
      main.py                        App, prepare_agent_input, entrypoint build_agent, agent<->tools graph
      state.py                       LangGraph state (messages, snapshot, tool_token, tool_endpoint, task, memory_context, tool_rounds)
      llm.py                         ChatOpenAI from LLM_API_KEY / LLM_BASE_URL / LLM_MODEL
      system_message.py              prompts for chat / summary / insight
      tool_schema.py                 OpenAI tool schemas (mirror of backend prompts/tools)
  tests/test_offline.py              schema parity, prompt shapes, manifest/secret placeholders
```

## Deploy

From `agent-engine/agents/app-agent/` (or the repo root with the CLI's project context):

```sh
agentengine agent validate
# Workspace secrets (LLM connection). Never commit values.
agentengine secret set LLM_API_KEY --scope workspace
agentengine secret set LLM_BASE_URL --scope workspace      # https://api.openai.com/v1 or https://openrouter.ai/api/v1
agentengine secret set LLM_MODEL --scope workspace         # e.g. gpt-4o-mini
# Project secrets for the memory service (skip memory if you set PREFIX_AGENT_ENGINE_MEMORY=0):
agentengine secret set MONGODB_URI --project-scope
agentengine secret set VOYAGE_API_KEY --project-scope
agentengine memory configure --context <agent-engine-project-id>
agentengine memory apply
agentengine memory status
# Egress: set app.example.com → <domain> under network.egress in agent.yaml first.
agentengine build && agentengine deploy
agentengine workspace sessions list
```

`agent.yaml` notes:
- `entrypoint: agent_app.main:app`, `framework: langgraph`.
- `features.durable_workflow: true`, `features.memory: false` — app-bound memory stays off because
  FastAPI invokes as a service account and app-bound memory writes cannot target another user.
- `sandboxes.agent.secrets` only lists `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`; never inject
  `MONGODB_URI` or `VOYAGE_API_KEY` into the agent sandbox.
- `network.egress` allowlist: LLM provider hosts + your `<domain>` (for tool callbacks) on 443.

## Backend configuration

```sh
PREFIX_AGENT_ENGINE_PROJECT_ID=<project-id>
PREFIX_AGENT_ENGINE_WORKSPACE_ID=<workspace-id>
PREFIX_AGENT_ENGINE_CLIENT_ID=<service-account-client-id>
PREFIX_AGENT_ENGINE_CLIENT_SECRET=<service-account-client-secret>
PREFIX_AGENT_ENGINE_BASE_URL=https://agentengine.mongodb.com     # optional
PREFIX_AGENT_TOOL_SECRET=<openssl rand -hex 32>                  # from scripts/generate-secrets.sh
PREFIX_AGENT_TOOL_ENDPOINT=https://<domain>/api/agent/tool       # default: PREFIX_APP_URL + /api/agent/tool
PREFIX_APP_URL=https://<domain>
PREFIX_AGENT_ENGINE_MEMORY=1                                     # 0 to disable hosted memory
PREFIX_LLM_MODEL=gpt-4o-mini                                     # display label only
```

Restart the backend, then verify:

```sh
curl -s https://<domain>/api/agent/status -H "Authorization: Bearer <session-token>"
# → {"mode":"llm","model":"...","name":"...","notes":0}
# In the UI: Settings shows "Agent: Running as LLM · ..."; the dashboard agent panel shows insight + chat.
```

## Protocol

**Invoke** (`backend/app/services/agent/engine.py`): OAuth client-credentials token
(`POST {base}/api/v1/oauth/token`, cached, refreshed on 401), then
`POST {base}/api/v1/projects/{project}/workspaces/{workspace}/invoke` with headers
`Authorization: Bearer …`, `Accept: application/vnd.agent-engine-2026-09-20-preview+json`,
`X-Session-ID: <stable per-user session id>` (`st-…` from `agent_sessions`). Reply:
`{"success": true, "response": "<text>"}`; anything else → `503`.

**Payload** (`remote.build_payload`): `message`, `task` (`chat|summary|insight`), `snapshot`
(profile, items stats+rows, calendar slice, recent notes, today/hour), `history` (unused by default),
`tool_token` (HS256, `sub`=user id, `scope=agent_tool`, 15 min, `jti`), `tool_endpoint`,
`app_user_id`, `app_session_id`, `turn_id`, `memory_context`. Do not rename `app_*` to `user_id` /
`session_id`: the invoke gateway strips those reserved top-level fields.

**Tools**: the agent posts `{"name": "...", "args": {...}}` to `tool_endpoint` with
`Authorization: Bearer <tool_token>`. FastAPI verifies the JWT (`PREFIX_AGENT_TOOL_SECRET`), checks
`scope`, and runs `run_tool(name, args)` under `run_as(sub)` with auth mode `agent`; tenant scoping
and the `agent_tool_calls` audit trail apply automatically. Tool results are strings (often JSON).
Every tool call is appended to the tenant's `agent_tool_calls`; `GET /api/agent/tool-calls` and
`/admin` show them.

**Sessions**: `X-Session-ID` is stable per user; the LangGraph checkpointer keeps conversation state
across turns. `DELETE /api/agent/history` clears the archive and rotates the session id. Structured
tasks (`summary`, `insight`) use ephemeral session ids and call `app.finish_session()`.

**Memory**: FastAPI owns memory via the hosted `agent-engine-sdk-memory` SDK:
`build_context(query, session_id, user_id)` → `memory_context` in the payload;
`record_turn(role, text, session_id, idempotency_key, user_id)` after each chat turn; `save_fact`
for the `remember` tool. All calls pass the explicit end-user id. Every operation is best-effort —
failures are logged and ignored. Project memory settings live in `project-config.yaml`.

## Adding or changing tools

1. `agent-engine/agents/app-agent/src/agent_app/tool_schema.py` — add the schema to `TOOLS`.
2. `backend/app/services/agent/prompts.py` — mirror it (`TOOLS` / `TOOL_NAMES`).
3. `backend/app/services/agent/tools.py` — implement `_execute_tool` branch, validate args, call the
   same use case the UI uses, return a short human/JSON string.
4. `backend/app/services/agent/context.py` — include any read data the model needs in the snapshot.
5. `system_message.py` — describe the tool and guardrails in the chat prompt.
6. `evals/run.py` — add the name to `READ_TOOLS`/`WRITE_TOOLS`; add cases to `evals/cases.json`.
7. Run offline tests: `python -m pytest -q evals/test_runner.py agent-engine/tests`.
8. Rebuild and redeploy the Agent Engine workspace (`agentengine build && agentengine deploy`).

Keep destructive tools explicit (confirmation flag), never expose password/account/notification
changes as tools, and never put secrets in the snapshot.

## Evals

```sh
# Offline (always, no network)
python -m pytest -q evals/test_runner.py agent-engine/tests
# Live deterministic suite (temp accounts are created and deleted)
EVAL_BASE_URL=https://<domain> python3 evals/run.py --group tools --verbose
# With optional LLM judge (OpenRouter/OpenAI-compatible key via env, never argv)
OPENROUTER_API_KEY=... python3 evals/run.py --judge --judge-base-url https://openrouter.ai/api/v1 --judge-model gpt-4o-mini
```

## Troubleshooting

| Symptom | Check |
|---------|-------|
| `503 ... Atlas Agent Engine` | Backend `PREFIX_AGENT_ENGINE_*` env missing/incomplete. |
| `Agent Engine token exchange failed` in logs | Wrong client id/secret, or the service account lacks workspace access. |
| `Agent Engine invoke failed: HTTP 404/403` | Wrong project/workspace id, or the workspace is not deployed. |
| Tool calls time out / `Tool error` | `agent.yaml` egress allowlist missing `<domain>` (or LLM host), or `PREFIX_AGENT_TOOL_ENDPOINT` is wrong. |
| `401` from `/api/agent/tool` | `PREFIX_AGENT_TOOL_SECRET` mismatch between signing backend and verifying backend (same backend signs and verifies — usually a restart mid-turn or a clock skew). |
| `503 ... invalid summary/insight` | Model returned non-JSON; check workspace LLM secrets/model and `agentengine` logs. |
| Chat works but memory never recalls | Memory not configured: check `agentengine memory status`, `VOYAGE_API_KEY`, `MONGODB_URI`, `project-config.yaml` extraction LLM, and that `PREFIX_AGENT_ENGINE_MEMORY` is not `0`. |
| `agentengine build` uploads `.env`/secrets | `.agentengineignore` + platform floor exclude `.env*`, `*.pem`, `*.key`, `.agentengine/`; never force-add them. |
