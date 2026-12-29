# Architecture

The starter is split into four deployable/runnable pieces that share one contract: the FastAPI HTTP
API and the environment variable prefix `STARTER_`.

```
frontend/      TanStack Start (React 19) → same-origin /api/*
backend/       FastAPI app (factory + lifespan) → Repo → MongoDB | JSON files
agent-engine/  Atlas Agent Engine workspace (LangGraph SDK) → tools call back to /api/agent/tool
deploy/        Caddy (TLS, headers, rate limits) in front of backend + frontend containers
```

## Backend

### App factory & lifespan (`app/main.py`)

`create_app()` builds the FastAPI application: logging, middleware, CORS, routers, exception
handlers, `/api/health`, `/api/ready`, `/api/export`, `/api/reset`. `lifespan` refuses to start when
`STARTER_OAUTH_DEV=1` is combined with `STARTER_REQUIRE_AUTH=1`, runs forward-only migrations
(`app/migrations.py`, tracked in `meta/schema`) and starts the push reminder loop when VAPID keys
are configured and `STARTER_REMINDER_LOOP` is not `0`. Uvicorn serves the module-level
`app = create_app()`; tests import `create_app()` or override `app.state.repo` / `app.state.clock`.

### Request pipeline

1. **Middleware** (`observe_and_limit`): assigns/propagates `X-Request-ID`, timestamps the request,
   applies the in-process fixed-window rate limiter (`app/ratelimit.py`) keyed by client IP for
   credential/analytics/tool-callback buckets or by a hash of the bearer token otherwise, logs
   access lines, catches unhandled exceptions as `500 {"detail","requestId"}` and adds
   `X-Response-Time-ms`.
2. **CORS**: explicit origins from `STARTER_APP_URL` (plus `localhost:5173` only when auth is not
   required). Production is same-origin through Caddy so CORS is not needed.
3. **Dependencies** (`app/dependencies.py`):
   - `get_repo` / `get_clock` read `app.state` (overridable in tests).
   - `optional_principal` / `require_principal` resolve the HttpOnly session cookie (or a Bearer
     token / `X-API-Key` for scripts and agent callbacks) to a session user, the static service
     token (`STARTER_API_TOKEN`, maps to the `local` workspace) or the implicit `local` user; they
     enforce `STARTER_REQUIRE_AUTH`, then bind `user_id`, auth mode and the request repository into
     context variables for the whole request.
   - `require_session` narrows to real account sessions; `require_admin` narrows to sessions whose
     email is in `STARTER_ADMIN_EMAILS`.
   - Use-case providers construct services with the request repository/clock (FastAPI DI).
4. **Router → use case → repository.** Routers are thin. Use cases (`app/services/*.py`) own
   validation, domain rules and event publishing. `Repo` (`app/repository.py`) is the only layer
   touching storage.

### Repository & tenancy (`repository.py`, `db.py`, `tenancy.py`)

- `Repo` exposes `insert`, `get`, `list`, `update`, `delete`, `unset`, `upsert_by`, `ping`,
  `list_global`, `assign_owner` and a `transaction()` unit of work (multi-document Mongo
  transactions where supported; snapshot-and-restore for the JSON store).
- Tenant-scoped collections are filtered/stamped with `userId = current_user_id()` automatically;
  `GLOBAL_COLLECTIONS = {users, sessions, oauth_states, meta, analytics_events}` are global.
- MongoDB is used when `MONGODB_URI` is set (`MongoStore` creates indexes: unique emails, hashed
  session tokens, OAuth state, analytics TTL, tenant compound indexes). Otherwise the JSON store
  persists one file per collection in `STARTER_DATA_DIR` with an in-process lock and atomic writes.
  The JSON fallback is single-process — run one uvicorn worker or move to MongoDB to scale out.
- `current_repo()` returns the request-bound repository (set by the principal dependencies) or the
  module default for background jobs and direct service calls.

### Errors, events, clocks

- `app/errors.py`: `DomainError` subclasses carry HTTP status codes; one exception handler renders
  `{"detail": ...}`.
- `app/events.py`: synchronous in-process `EventBus`. `app/eventlog.py` subscribes once, logs
  `event=... actor=... rid=... payload=...`, redacts credential-like keys via `sanitize()` and
  appends to the tenant-scoped `events` collection (`STARTER_EVENT_LOG=0` disables persistence).
  `GET /api/events` exposes the current tenant's audit trail.
- `app/clock.py`: all "today / now" logic goes through `Clock`, which converts UTC to the tenant's
  IANA timezone from `settings` (default `UTC`). Tests freeze it with `clock.freeze(...)`.

### Auth (`services/auth.py`, `services/oauth.py`, `routers/auth.py`)

- Passwords: PBKDF2-HMAC-SHA256, 210k iterations, 16-byte random salt, constant-time compare.
- Sessions: 32-byte urlsafe token set once as an `HttpOnly; SameSite=Lax` cookie (name
  `STARTER_SESSION_COOKIE`, default `starter_session`; `Secure` derived from the forwarded HTTPS
  scheme or forced with `STARTER_COOKIE_SECURE=1`); only its SHA-256 hash is stored; 30-day sliding
  expiry (write at most hourly); logout deletes; password change rotates every session and resets the
  cookie; expired sessions are cleaned opportunistically. Auth responses still include the token in
  JSON and the API still accepts `Authorization: Bearer` for scripts/agent callbacks.
- Registration creates the account and a tenant `settings` row (`onboarded: false`). Optional cap
  with `STARTER_MAX_USERS`.
- OAuth (Google, Apple): server-side authorization-code flow. Single-use, 10-minute state stored in
  `oauth_states` and bound to provider + intent (`login` or `calendar`). Apple uses an ES256 client
  secret signed with the `.p8` key, a nonce in the id_token, and JWKS verification. Google exchanges
  the code server-side and reads the profile from the userinfo endpoint. The callback sets the
  session cookie and redirects to `<frontend>/login` (legacy `#oauth_token=` fragments are consumed
  once and stripped by the login page).
- **Account linking / pre-hijack guard**: an already-linked subject signs in directly. Otherwise
  only verified provider emails link to existing accounts, and only when that account was itself
  created by/verified with a provider (`emailVerified` or existing `oauth`). Password accounts are
  *not* email-verified, so an OAuth sign-in with the same email is refused (`account_exists`);
  otherwise an attacker could pre-register `victim@example.com` with a password and keep access
  after the victim uses Google/Apple. New accounts are created with `emailVerified: true`.
- Dev mode (`STARTER_OAUTH_DEV=1`) serves a local consent page for unconfigured providers so OAuth
  can be exercised without credentials. The app refuses to start if combined with auth-required.

### Admin (`services/admin.py`, `routers/admin.py`, `admin_access.py`)

`/api/admin/*` requires an account session whose email is in `STARTER_ADMIN_EMAILS` (empty =
disabled). Endpoints: `overview` (collection counts, storage, schema version, auth mode),
`users` (accounts with item/session counts — no hashes), `events` (filter by type/user),
`analytics` (same summary as the token-protected analytics endpoint), `tool-calls` (agent audit
trail). The `/admin` page renders the same data.

### Analytics (`services/analytics.py`, `routers/analytics.py`, `frontend/src/lib/analytics.ts`)

First-party, cookie-free. The browser keeps a random `visitorId` in localStorage (opt-out and Do Not
Track honoured), posts batches to the public `POST /api/analytics/events`, and the backend stores
only allowlisted event names (kept in sync by an offline test), a normalized path (`/items/:id`),
referrer host, a small scalar `props` map, timestamp and `userId` when signed in. Summaries are
available at `GET /api/analytics/summary` (Bearer `STARTER_ANALYTICS_TOKEN`) and `/api/admin/analytics`.
Retention: `STARTER_ANALYTICS_RETENTION_DAYS` (default 180) via Mongo TTL index or JSON prune-on-write.
Deleting an account removes its linked analytics events.

### Maintenance

`GET /api/export` returns the tenant's collections excluding credentials, sessions, OAuth state,
push subscriptions, calendar tokens and agent runtime state. `POST /api/reset {keepSettings}`
deletes tenant-scoped collections except `settings`, `notification_prefs`, `push_subscriptions` and
`calendar_accounts` (unless `keepSettings=false`). `DELETE /api/auth/me` deletes the account and all
its documents (password confirmation required when the account has a password).

### Token encryption (`services/crypto.py`)

Fernet encryption helper for third-party tokens at rest. Key: `STARTER_TOKEN_KEY` (Fernet key,
generated by `scripts/generate-secrets.sh`); fallback derives a key from
`STARTER_GOOGLE_CLIENT_SECRET` or `STARTER_AGENT_TOOL_SECRET` so single-provider setups work with
less configuration. Set an explicit key in production so rotating an OAuth secret does not
invalidate stored tokens.

### Google Calendar, read-only (`services/google_calendar.py`, `routers/calendar.py`)

Connect flow reuses the Google OAuth client with `calendar.readonly`, `access_type=offline`,
`prompt=consent`, and an OAuth state with `intent=calendar` bound to the signed-in user id. Tokens
are stored encrypted in `calendar_accounts` (unique per tenant) together with a normalized cache of
the next 7 days of primary-calendar events. `GET /api/calendar/status` returns connection state and
upcoming events (auto-syncing when stale), `POST /api/calendar/sync` forces a refresh,
`POST /api/calendar/disconnect` revokes the refresh token and deletes the row. `calendar_context()`
adds a compact event slice to the agent's workspace snapshot. The integration never writes to
Google Calendar.

### Web Push reminders (`services/reminders.py`, `routers/push.py`)

Per-tenant preferences (`notification_prefs`: enabled, time HH:MM) and browser subscriptions
(`push_subscriptions`: endpoint + p256dh/auth keys, max 10 devices). Sending uses VAPID
(`STARTER_VAPID_PUBLIC_KEY/PRIVATE_KEY/SUBJECT`) via `pywebpush`; 404/410 endpoints are pruned.
`run_due_reminders(now_utc)` iterates all users, runs inside each tenant, and sends at most one
notification per local day at the chosen time when the reminder condition holds. The example
condition is "there are open items due today or overdue" (`_pending_items` / `reminder_payload`) —
customize it for your domain. The in-process loop (`reminder_loop`) checks every
`STARTER_REMINDER_INTERVAL_SECONDS` (default 60) in the single uvicorn worker; disable with
`STARTER_REMINDER_LOOP=0` and call `run_due_reminders` from cron instead if you prefer.

### Agent plumbing (`services/agent/*`, `routers/agent.py`)

| Module | Responsibility |
|--------|----------------|
| `engine.py` | `AgentEngineClient`: OAuth client-credentials token (cached per worker), `POST {base}/api/v1/projects/{project}/workspaces/{workspace}/invoke` with `Accept: application/vnd.agent-engine-2026-09-20-preview+json` and `X-Session-ID`. Retries once on 401. Raises `ServiceUnavailable` (HTTP 503) when unconfigured/unavailable — there is no fake fallback. |
| `remote.py` | `tool_secret()`, `tool_endpoint()` (from `STARTER_AGENT_TOOL_ENDPOINT` or `STARTER_APP_URL + /api/agent/tool`), `tool_token()` (HS256, `sub` = user id, `scope=agent_tool`, 15 min, `jti`), `build_payload()` (message, task, snapshot, history, tool token/endpoint, custom ids `app_user_id`/`app_session_id`, turn id, `memory_context`; reserved gateway field names are avoided). |
| `memory.py` | Tenant-scoped `agent_messages` archive, `agent_notes`, and one stable `agent_sessions.sessionId` per user (`st-…`) used as `X-Session-ID`; clear-history rotates it so the checkpointer starts fresh. |
| `memory_service.py` | Hosted Memory SDK pattern: `build_context(query, session_id, user_id)`, `record_turn(role, text, session_id, idempotency_key, user_id)`, `save_fact(text, label, user_id)`. Every call passes the explicit end-user id (the service account cannot act as a user in app-bound memory) and is best-effort. Disabled when `STARTER_AGENT_ENGINE_MEMORY=0` or unconfigured. |
| `prompts.py` / `tools.py` | `TOOLS` schema list, `TOOL_NAMES`, `run_tool(name, args, store)` executing inside the caller's tenant, recording sanitized audit rows in `agent_tool_calls`. Example tools: `list_items`, `create_item`, `remember`. |
| `context.py` | Compact workspace snapshot sent every invocation: today/now/hour, profile (name/timezone/onboarded), items (stats + up to 50 rows), calendar slice, recent notes. |
| `chat.py` | `chat()` (task `chat`, tool loop allowed), `summary()` (task `summary`, one-shot JSON → validated into `AgentSummary`), `history_payload()`, `status()`; `parse_json_object()` tolerates fenced JSON. |
| `insight.py` | Task `insight`: signature = screen + entity + date + workspace snapshot (minus hour) + 6-hour bucket; cached per tenant in `agent_insights`; validated into `AgentInsight`; invalid JSON → 503. |
| `audit.py` | `record_tool_call()` / `tool_calls()` over `agent_tool_calls`. |

**Approval-gated workflows.** `services/agent/proposals.py` is the shared proposal store
(`agent_proposals`: `pending → approved/rejected`, `_apply` hook), `services/agent/workflow_tasks.py`
invokes a structured JSON task with recalled memory, and `services/agent/workflow_scheduler.py`
runs per-user daily briefs + weekly reviews once per local day/ISO week. `services/workflows.py`
is the starter's example (`item_plan`: approving creates the proposed items via `ItemUseCases`),
`routers/workflows.py` exposes `/api/agent/workflows/*` + `/api/agent/proposals/*`, and
`components/ProposalCards.tsx` renders pending proposal cards with approve/reject actions. Apps
replace the workflow parser + `_apply` hook with their domain logic and keep the shared store,
scheduler, task helper and cards. Env knobs: `STARTER_WORKFLOW_LOOP`,
`STARTER_WORKFLOW_INTERVAL_SECONDS`, `STARTER_DAILY_BRIEF_HOUR`, `STARTER_WEEKLY_REVIEW_DAY`
(0=Mon…6=Sun), `STARTER_WEEKLY_REVIEW_HOUR`.

**Tool callback.** `POST /api/agent/tool` is on its own router without a user principal. It requires
`Authorization: Bearer <jwt>` signed with `STARTER_AGENT_TOOL_SECRET` (HS256), checks
`scope == "agent_tool"` and a `sub`, then runs `run_tool` under `run_as(sub)` with auth mode
`agent`. The user-facing `/api/agent/*` routes are on a separate router protected by
`require_principal`. Agent Engine never holds database or API credentials.

**Structured tasks.** `task` selects the prompt shape in the agent (`summary`, `insight`, `proposal`,
or `chat`). For structured tasks the agent does a single plain LLM call (no tools), returns JSON, and
calls `app.finish_session()` to release the ephemeral sandbox. FastAPI validates the JSON and fails
with 503 rather than inventing a fallback.

## Frontend

- **Routing**: TanStack Start file routes in `src/routes/` (`__root`, `index`, `login`, `settings`,
  `admin`, `privacy`, `terms`). `routeTree.gen.ts` is generated by the plugin during build/dev.
  `/`, `/privacy`, `/terms` are prerendered by Nitro; `/login` stays dynamic because it reads
  `?mode=register` and `?oauth_error=`.
- **API contracts**: `src/lib/api.ts` is the single fetch wrapper; every response is parsed with a
  zod schema from `src/lib/schemas.ts` (`.passthrough()` so additive backend fields do not break
  clients). Mismatches raise a descriptive error.
- **Query cache**: `src/lib/query.ts` — a ~130-line dedupe/stale-while-revalidate cache with a
  `useQuery(key, fetcher, {staleMs})` hook, `invalidateQueries(prefix)`, and a global `refresh`
  event on the typed bus (`src/lib/bus.ts`). `refresh` skips `agent-insight:*` keys unless
  `{ insight: true }` is passed.
- **Session token**: `localStorage["starter:token"]` via `src/lib/token.ts`; OAuth callbacks land on
  `/login#oauth_token=…`, which is stored and stripped from the URL.
- **Pages**: `/` shows the landing page to anonymous visitors when auth is required, otherwise the
  dashboard shell (item CRUD + agent panel). `/login` handles email/password and OAuth. `/settings`
  hosts profile, account, notifications/push, Google Calendar, privacy and data management.
  `/admin` is the operator console; `/privacy` and `/terms` are template legal pages.
  `src/lib/legal.ts` and `src/lib/seo.ts` hold the branding/legal placeholders.
- **PWA & notifications**: `public/manifest.webmanifest`, `public/sw.js` (offline shell for
  navigations, push + notificationclick handlers, `/api/*` always network), `public/sw-register.js`,
  `src/lib/notifications.ts` (Notification API with service-worker fallback and timeouts),
  `src/lib/push.ts` (VAPID subscription helpers).
- **Design system**: `src/styles/app.css` defines CSS variables (tokens) and aura-glass primitives
  (`.glass`, `.glass-soft`, `.btn*`, `.pill`, `.input`, `.eyebrow`, `.gradient-text`, `.glow`).
  Components use Tailwind utilities plus these primitives.
- **Dev proxy**: `vite.config.ts` proxies `/api/*` to `STARTER_API` (default `http://127.0.0.1:8000`)
  with `redirect: 'manual'` so OAuth redirects reach the browser.

## Agent Engine workspace

`agent-engine/` uses the two-level Atlas Agent Engine layout:

- `project-config.yaml`: memory settings (Voyage embeddings `voyage-4-large`/1024, extraction LLM
  `provider: openai`, `api_key_secret: LLM_API_KEY`, extraction categories, capacity).
- `agents/app-agent/`: `agent.yaml` (entrypoint `agent_app.main:app`, framework
  `langgraph`, `durable_workflow: true`, `memory: false`, sandbox secrets `LLM_API_KEY`,
  `LLM_BASE_URL`, `LLM_MODEL`, egress allowlist `api.openai.com`, `openrouter.ai`,
  `app.example.com` — replace with your domain), `pyproject.toml`, `env.example`, `dev.yaml`,
  `src/agent_app/{main,state,llm,system_message,tool_schema}.py`.

The graph is `agent ↔ tools` compiled with `app.checkpointer()`. The payload → state mapping lives in
`prepare_input` (`@app.prepare_agent_input`). Tools are executed by posting
`{"name", "args"}` to the tool endpoint with the invocation's JWT. See
[`agent-engine/README.md`](../agent-engine/README.md).

## Configuration reference

| Variable | Default | Purpose |
|----------|---------|---------|
| `STARTER_DATA_DIR` | `backend/data` | JSON store directory (when `MONGODB_URI` is unset) |
| `MONGODB_URI`, `MONGODB_DB` | —, `starter` | MongoDB connection + database name |
| `STARTER_REQUIRE_AUTH` | off | Require accounts (set `1` in production) |
| `STARTER_API_TOKEN` | — | Static service token mapping to the local workspace |
| `STARTER_MAX_USERS` | unlimited | Cap total accounts |
| `STARTER_ADMIN_EMAILS` | empty (disabled) | Comma-separated admin allowlist for `/admin` and `/api/admin/*` |
| `STARTER_APP_URL` | — | Public origin(s), comma-separated: CORS + OAuth redirects + tool endpoint |
| `STARTER_SESSION_COOKIE` | `starter_session` | HttpOnly session cookie name |
| `STARTER_COOKIE_SECURE` | from forwarded scheme | Force `Secure` on session cookies (set `1` in HTTPS production) |
| `STARTER_API_INTERNAL_URL` | `STARTER_API` / `http://127.0.0.1:8000` | Frontend SSR base URL for backend calls (compose sets `http://backend:8000`) |
| `STARTER_OAUTH_DEV` | off | Local-only simulated Google/Apple consent |
| `STARTER_GOOGLE_CLIENT_ID/SECRET/REDIRECT_URI` | — | Google OAuth (+ Calendar) |
| `STARTER_APPLE_CLIENT_ID/TEAM_ID/KEY_ID/PRIVATE_KEY(_PATH)/REDIRECT_URI` | — | Sign in with Apple |
| `STARTER_TOKEN_KEY` | derived | Fernet key for encrypting third-party tokens |
| `STARTER_AGENT_ENGINE_PROJECT_ID/WORKSPACE_ID/CLIENT_ID/CLIENT_SECRET/BASE_URL` | —, `https://agentengine.mongodb.com` | Agent Engine workspace + service account |
| `STARTER_AGENT_TOOL_SECRET` | — | HS256 secret for the tool callback JWT (32+ random bytes) |
| `STARTER_AGENT_TOOL_ENDPOINT` | `<STARTER_APP_URL>/api/agent/tool` | Tool callback URL sent to the agent |
| `STARTER_AGENT_ENGINE_MEMORY` | on when configured | Set `0` to disable hosted long-term memory |
| `STARTER_LLM_MODEL` | — | Display label for the Settings/status UI |
| `STARTER_VAPID_PUBLIC_KEY/PRIVATE_KEY/SUBJECT` | —, `mailto:you@example.com` | Web Push signing |
| `STARTER_REMINDER_LOOP`, `STARTER_REMINDER_INTERVAL_SECONDS` | `1`, `60` | In-process reminder scheduler |
| `STARTER_ANALYTICS_TOKEN` | — | Protects `GET /api/analytics/summary` |
| `STARTER_ANALYTICS_RETENTION_DAYS` | `180` | Analytics event retention |
| `STARTER_RATE_LIMIT*` | see `.env.example` | `0` disables; per-bucket limits |
| `STARTER_LOG_LEVEL`, `STARTER_EVENT_LOG` | `INFO`, `1` | Logging level; event persistence |

Compose/Caddy-only variables: `STARTER_DOMAIN`, `STARTER_HTTP_PORT`, `STARTER_HTTPS_PORT`,
`BACKEND_IMAGE`, `FRONTEND_IMAGE`, `CADDY_IMAGE`.

## Template & scaffolding

The repository doubles as a Copier template and a deterministic scaffold script:

- `scripts/scaffold.py` (stdlib only) copies or transforms the tree: it deletes starter-only tooling and
  integration-owned files, strips `scaffold:<integration>` markers (dropping marked code for removed
  integrations), renames every placeholder (env prefix, slug, display name, Compose project/volume/images,
  Droplet directory, backups, SSH alias, MongoDB database, browser storage keys, domain, logger names) and
  verifies no starter placeholders remain. `scripts/scaffold.sh` is the user-facing wrapper;
  `scripts/tests/test_scaffold.py` exercises it and checks that markers are balanced.
- `copier.yml` asks for `app_name`, `slug`, `prefix`, `package`, `domain`, `remove` and `git_init`, copies
  the files verbatim (Jinja only renders the answers file), then runs the same `scaffold.py --in-place
  --from-answers` task so both paths stay identical. The answers file (`{{ _copier_conf.answers_file }}`
  template → `.copier-answers.yml`) lets `copier update --trust` 3-way-merge starter changes later.
- The Agent Engine workspace uses generic names (`agents/app-agent`, module `agent_app`) and the scaffold
  never renames paths, so Copier updates do not resurrect stale directories. `.starter-template` marks the
  starter repo itself and is excluded from generated apps.
- Optional integrations live behind markers: `analytics`, `admin`, `agent`, `calendar`, `push`, `oauth`
  (removing `oauth` also removes `calendar`). See `docs/customization.md` §7 before adding code, files,
  tests, workflow steps or env examples that belong to one of them.

