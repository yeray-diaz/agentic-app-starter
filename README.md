# agentic-app-starter

A production-grade starter for **agentic full-stack apps**: accounts and tenancy, an owner-only
admin console, first-party analytics, opt-in push reminders, a read-only calendar integration, a
generic **LangGraph agent on Atlas Agent Engine**, a deployable Docker/Caddy stack, CI/CD, evals —
and a reusable [`SKILL.md`](./SKILL.md) that tells a coding agent how to scaffold a new app from it.

It is deliberately **domain-agnostic**: no product copy, branding, seed data or business logic. The
only example domain is a tiny `items` resource used to demonstrate the patterns end to end. Replace
it with your own.

> Everything in this repo is a placeholder or safe default. There are no real credentials,
> personal identifiers or infrastructure. Run `./scripts/verify-no-secrets.sh` before every push.

## What's included

| Area | What you get |
|------|--------------|
| **Backend (FastAPI)** | App factory + lifespan, DI use-case pattern, `Repo` abstraction over MongoDB or a JSON-file fallback, per-request tenant scoping, PBKDF2 email accounts + hashed sessions, Google/Apple OAuth with a pre-hijack guard, admin allowlist console/APIs (stats, users, events, analytics, tool-call audit), first-party analytics + event log, in-process rate limiting, request IDs, readiness/health, settings/export/reset, encrypted-at-rest token helper, Google Calendar read-only connect/sync/disconnect, Web Push reminder scheduler + VAPID, generic agent client/tool boundary, pytest suite (100+ tests). |
| **Frontend (TanStack Start + React 19 + Tailwind v4 + zod + Vitest + Playwright)** | Login/register/OAuth buttons, session token storage, typed API client with zod contracts, tiny query cache, dashboard shell with the example CRUD resource and an agent panel, settings shell (profile, account, notifications/push, Google Calendar, privacy, export/reset), admin console, legal page templates, PWA manifest + service worker + notifications, aura-glass design tokens, error boundaries, Vitest tests, Playwright smoke suite. |
| **Agent Engine (Atlas Agent Engine LangGraph SDK)** | Two-level project layout (`project-config.yaml` + `agents/starter-agent/`), generic LangGraph agent/tool loop with a short-lived HS256 tool-callback JWT, stable `X-Session-ID` checkpointer sessions, chat + structured JSON tasks (`summary`, `insight`), hosted memory SDK pattern (`build_context` / `record_turn` / `save_fact`) scoped per user, two example tools + `remember`, offline tests. |
| **Ops / deploy** | Dockerfiles for backend, frontend and Caddy (rate-limit plugin), `compose.yaml`, Caddyfile (security headers, CSP, edge rate limits), Droplet provisioning/deploy/remote-up/analytics-report scripts, backup + restore scripts (age-encrypted, optional offsite), VAPID key generator, secret generator, secret scanner, `.env.example`, GitHub Actions (tests, Playwright e2e, real-Mongo integration, compose smoke, GHCR images, SSH deploy), evals workflow, uptime workflow, Dependabot. |
| **Evals** | Stdlib-only behavioural eval harness (`evals/run.py`), example cases (`evals/cases.json`), offline tests, weekly/manual workflow with optional LLM judge. |
| **Skill** | [`SKILL.md`](./SKILL.md) + [`skills/references/`](./skills/references/) for scaffolding a new production app from this starter. |

## Architecture

```
                    ┌──────────────────────────── browser ────────────────────────────┐
                    │  TanStack Start (React 19, Tailwind v4, zod API contracts)       │
                    │  /  /login  /settings  /admin  /privacy  /terms   + PWA SW       │
                    └───────────────────────────────┬─────────────────────────────────┘
                                                    │ same-origin  /api/*
                                    ┌───────────────▼────────────────┐
                                    │  Caddy: TLS, HTTP→HTTPS,       │
                                    │  security headers + CSP,       │
                                    │  edge rate limits              │
                                    └───────┬────────────────┬───────┘
                                 /api/*     │                │  everything else
                          ┌─────────────────▼─────┐   ┌──────▼───────────────────┐
                          │  FastAPI backend      │   │  Nitro node server (:3000)│
                          │  middleware: request  │   └──────────────────────────┘
                          │  id, timing, limits   │
                          │  dependencies: auth → │
                          │  principal → tenant   │
                          │  routers → use cases  │
                          │  → Repo (Mongo/JSON)  │
                          └───┬───────────┬───────┘
                              │           │  /api/agent/tool  (HS256 JWT, 15 min)
                  Web Push    │           │  ◄──────────────────────────────┐
                  (VAPID)     │           │                                 │
                              ▼           ▼                                 │
                     browser push     Atlas Agent Engine workspace  ───────┘
                     service           (LangGraph agent: LLM + tools +
                                       checkpointer sessions)
                              ▲
                              │ hosted Memory SDK (per-user user_id/session_id)
                              └── FastAPI owns long-term memory I/O → Agent Engine memory service
```

**Request lifecycle.** Caddy routes `/api/*` to FastAPI. Middleware assigns a request ID, applies
rate limits and logs timing. FastAPI dependencies resolve the caller (`require_principal`), bind the
tenant (`userId`, auth mode, repo) into context variables, then build a **use case** with the
request-scoped repository. Repositories automatically scope user-owned collections to the current
tenant; global collections (users, sessions, OAuth state, meta, analytics) are explicit. Domain facts
are published on an in-process event bus and persisted as an append-only `events` audit log.

**Agent flow.** `POST /api/agent/chat` archives the turn, retrieves per-user memory, builds a compact
workspace snapshot and signs a 15-minute HS256 tool token. FastAPI invokes the Agent Engine workspace
with a service-account token and the user's stable `X-Session-ID`. The LangGraph agent may call tools
back into `POST /api/agent/tool`, which verifies the JWT and executes them inside the user's tenant
context. `summary` and `insight` are one-shot structured-JSON tasks validated by FastAPI. Details:
[`docs/architecture.md`](./docs/architecture.md).

**Storage collections.** `users`, `sessions`, `oauth_states`, `meta`, `analytics_events` (global);
`settings`, `items`, `events`, `agent_messages`, `agent_notes`, `agent_sessions`, `agent_insights`,
`agent_tool_calls`, `calendar_accounts`, `notification_prefs`, `push_subscriptions` (tenant-scoped).

## Repository layout

```
backend/            FastAPI app, tests, Dockerfile, requirements.txt, VAPID key script
frontend/           TanStack Start app, tests, public PWA assets, Dockerfile
agent-engine/       Atlas Agent Engine project-config.yaml + agents/starter-agent/ + offline tests
deploy/             Caddyfile, Caddy Dockerfile (rate-limit plugin), cloud-init.yaml
scripts/            check.sh, verify-no-secrets.sh, generate-secrets.sh, deploy/provision/remote-up,
                    backup/restore, analytics-report
evals/              run.py, cases.json, test_runner.py, README.md
e2e/                smoke.mjs (Playwright)
docs/               architecture, setup, deploy, security, customization
skills/references/  checklists and runbooks used by SKILL.md
SKILL.md            reusable agent skill: scaffold a new production app from this starter
compose.yaml, .env.example, .github/workflows/*
```

## Quickstart (local)

Prerequisites: Python 3.11+ (3.12/3.13 tested), Node 22+, npm.

```sh
# 1) Backend — terminal A
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m uvicorn app.main:app --reload --port 8000
# optional local flags:
#   STARTER_OAUTH_DEV=1          simulate Google/Apple sign-in with an in-app consent page
#   STARTER_ADMIN_EMAILS=you@example.com   enable /admin for that account
#   STARTER_REQUIRE_AUTH=1       require accounts (default: local-first workspace without auth)

# 2) Frontend — terminal B
cd frontend
npm install
npm run dev            # http://localhost:5173 (proxies /api/* to 127.0.0.1:8000)

# 3) Tests
./scripts/check.sh     # secret scan + backend + evals/agent offline + frontend tests/build + e2e if servers are up
```

With no `.env` the backend uses a JSON store in `backend/data/` and starts empty. Register an account
(or use the local workspace), add an item, connect Google Calendar / enable push reminders once their
env vars are set, and try the agent once Agent Engine is configured.

## Testing & evals

```sh
# Backend
cd backend && .venv/bin/python -m pytest -q

# Evals harness + Agent Engine offline tests (no network, no LLM)
.venv/bin/python -m pytest -q evals/test_runner.py agent-engine/tests

# Frontend
cd frontend && npm test && npm run build

# E2E smoke (backend :8000 + frontend :5173 running; dev OAuth for the OAuth check)
STARTER_DATA_DIR=/tmp/starter-e2e STARTER_OAUTH_DEV=1 STARTER_APP_URL=http://localhost:5173 STARTER_ADMIN_EMAILS=e2e-admin@example.com \
  backend/.venv/bin/python -m uvicorn app.main:app --app-dir backend --port 8000 &
(cd frontend && npm run dev) &
E2E_REQUIRE_ADMIN=1 node e2e/smoke.mjs

# Live behavioural evals against a deployed agent (creates + deletes temp accounts)
EVAL_BASE_URL=https://app.example.com python3 evals/run.py --group tools --verbose
```

CI (`.github/workflows/ci.yml`) runs backend tests, evals/agent offline tests, the secret scan,
frontend tests + build, Playwright e2e, the backend suite against a real MongoDB replica set, and a
production compose smoke test (Caddy → backend + frontend) on every push/PR. See
[`docs/deploy.md`](./docs/deploy.md).

## Using the skill

[`SKILL.md`](./SKILL.md) is an agent skill (frontmatter `name` + `description`) that turns this
starter into a new production app. Point your coding agent at this repo and say, for example:

> Use the `agentic-app-starter` skill to scaffold a new app called **Acme Tracker** in `../acme-tracker`.

The skill walks the agent through: choosing the app name / package / env prefix / domain model,
copying the starter, renaming placeholders, removing unused integrations, generating `.env` and
secrets, configuring Google/Apple OAuth, deploying the Agent Engine workspace, generating VAPID
keys, setting up the Droplet + CI/CD, running tests/evals, and verifying no secrets were committed.
Reference runbooks live in [`skills/references/`](./skills/references/).

## Deploying

High level (full runbook in [`docs/deploy.md`](./docs/deploy.md)):

1. Provision a Droplet with `deploy/cloud-init.yaml` (`./scripts/provision-droplet.sh`), point your
   domain's A record at it.
2. First `./scripts/deploy-droplet.sh <ip>` syncs the code and creates `/opt/agentic-app-starter/.env`;
   fill in `STARTER_DOMAIN`, `STARTER_APP_URL`, `STARTER_REQUIRE_AUTH=1`, generated secrets
   (`./scripts/generate-secrets.sh`), optional OAuth / Atlas / VAPID / Agent Engine values.
3. Re-run `./scripts/deploy-droplet.sh <ip>`; Caddy gets TLS automatically.
4. For push-button deploys, set repository secrets `DROPLET_HOST`, `DROPLET_SSH_KEY` (optional
   `DROPLET_USER`, `DROPLET_KNOWN_HOSTS`); main pushes build GHCR images and deploy via SSH.
5. Optional: repository variables `APP_URL` (uptime workflow) and `EVAL_BASE_URL` (live evals).

## Documentation

- [`docs/architecture.md`](./docs/architecture.md) — layers, request lifecycle, agent protocol, data model, env reference.
- [`docs/setup.md`](./docs/setup.md) — local setup, Google/Apple OAuth, Agent Engine, VAPID, admin, analytics.
- [`docs/deploy.md`](./docs/deploy.md) — Droplet, DNS/TLS, CI/CD, backups, restore, uptime.
- [`docs/security.md`](./docs/security.md) — what protects what, and what to do before going public.
- [`docs/customization.md`](./docs/customization.md) — renaming, replacing the example domain, removing integrations.
- [`agent-engine/README.md`](./agent-engine/README.md), [`evals/README.md`](./evals/README.md).

## License

[MIT](./LICENSE).
