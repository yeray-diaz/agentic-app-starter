# agentic-app-starter

<!-- scaffold:starter:start -->
A production-grade, reusable **starter for agentic full-stack apps** — scaffold a new app from it with
`./scripts/scaffold.sh` or `copier copy`, and pull starter improvements later with `copier update`.
<!-- scaffold:starter:end -->
It ships with accounts and tenancy, an owner-only admin console, first-party analytics, opt-in push
reminders, a read-only calendar integration, a generic **LangGraph agent on Atlas Agent Engine**, a
deployable Docker/Caddy stack, CI/CD and evals.

It is deliberately **domain-agnostic**: no product copy, branding, seed data or business logic. The
only example domain is a tiny `items` resource used to demonstrate the patterns end to end. Replace
it with your own.

> Everything here is a placeholder or safe default. There are no real credentials,
> personal identifiers or infrastructure. Run `./scripts/verify-no-secrets.sh` before every push.

## What's included

| Area | What you get |
|------|--------------|
| **Backend (FastAPI)** | App factory + lifespan, DI use-case pattern, `Repo` abstraction over MongoDB or a JSON-file fallback, per-request tenant scoping, PBKDF2 email accounts + hashed sessions, Google/Apple OAuth with a pre-hijack guard, admin allowlist console/APIs (stats, users, events, analytics, tool-call audit), first-party analytics + event log, in-process rate limiting, request IDs, readiness/health, settings/export/reset, encrypted-at-rest token helper, Google Calendar read-only connect/sync/disconnect, Web Push reminder scheduler + VAPID, generic agent client/tool boundary, pytest suite (100+ tests). |
| **Frontend (TanStack Start + React 19 + Tailwind v4 + zod + Vitest + Playwright)** | Login/register/OAuth buttons with HttpOnly cookie sessions (no token in localStorage), typed API client with zod contracts, TanStack Query + route loaders with SSR prefetch/hydration (the server forwards cookies to the internal backend), dashboard shell with the example CRUD resource and an agent panel, settings shell (profile, account, notifications/push, Google Calendar, privacy, export/reset), admin console, legal page templates, PWA manifest + service worker + notifications, aura-glass design tokens, error boundaries, Vitest tests, Playwright smoke suite. |
| **Agent Engine (Atlas Agent Engine LangGraph SDK)** | Two-level project layout (`project-config.yaml` + `agents/app-agent/`), generic LangGraph agent/tool loop with a short-lived HS256 tool-callback JWT, stable `X-Session-ID` checkpointer sessions, chat + structured JSON tasks (`summary`, `insight`), hosted memory SDK pattern (`build_context` / `record_turn` / `save_fact`) scoped per user, two example tools + `remember`, offline tests. | <!-- scaffold:agent -->
| **Ops / deploy** | Dockerfiles for backend, frontend and Caddy (rate-limit plugin), `compose.yaml`, Caddyfile (security headers, CSP, edge rate limits), Droplet provisioning/deploy/remote-up/analytics-report scripts, backup + restore scripts (age-encrypted, optional offsite), VAPID key generator, secret generator, secret scanner, `.env.example`, GitHub Actions (tests, Playwright e2e, real-Mongo integration, compose smoke, GHCR images, SSH deploy), evals workflow, uptime workflow, Dependabot. |
| **Evals** | Stdlib-only behavioural eval harness (`evals/run.py`), example cases (`evals/cases.json`), offline tests, weekly/manual workflow with optional LLM judge. | <!-- scaffold:agent -->
| **Scaffolding** | `scripts/scaffold.sh` (or `copier copy`) to generate a renamed app, remove unused integrations, and `copier update` to pull starter fixes later; [`SKILL.md`](./SKILL.md) + [`skills/references/`](./skills/references/) tell coding agents how. | <!-- scaffold:starter -->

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

**Request lifecycle.** Caddy routes `/api/*` to FastAPI. The browser authenticates with an HttpOnly
session cookie (bearer tokens still work for scripts and agent callbacks); SSR loaders forward the
incoming `Cookie` header to the internal backend (`STARTER_API_INTERNAL_URL`), prefetch TanStack
Query keys and hydrate them into the page. Middleware assigns a request ID, applies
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
agent-engine/       Atlas Agent Engine project-config.yaml + agents/app-agent/ + offline tests  # scaffold:agent
deploy/             Caddyfile, Caddy Dockerfile (rate-limit plugin), cloud-init.yaml
scripts/            check.sh, verify-no-secrets.sh, generate-secrets.sh, scaffold.sh, deploy/provision/remote-up,
                    backup/restore, analytics-report
evals/              run.py, cases.json, test_runner.py, README.md  # scaffold:agent
e2e/                smoke.mjs (Playwright)
docs/               architecture, setup, deploy, security, customization
skills/references/  checklists and runbooks used by SKILL.md  # scaffold:starter
SKILL.md            reusable agent skill: scaffold a new production app from this starter  # scaffold:starter
copier.yml          Copier template answers + task: `copier copy` / `copier update`  # scaffold:starter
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

# Evals harness + Agent Engine offline tests (no network, no LLM)  # scaffold:agent
.venv/bin/python -m pytest -q evals/test_runner.py agent-engine/tests  # scaffold:agent

# Frontend
cd frontend && npm test && npm run build

# E2E smoke (backend :8000 + frontend :5173 running; dev OAuth for the OAuth check)
STARTER_DATA_DIR=/tmp/starter-e2e STARTER_OAUTH_DEV=1 STARTER_APP_URL=http://localhost:5173 STARTER_ADMIN_EMAILS=e2e-admin@example.com \
  backend/.venv/bin/python -m uvicorn app.main:app --app-dir backend --port 8000 &
(cd frontend && npm run dev) &
E2E_REQUIRE_ADMIN=1 node e2e/smoke.mjs

# Live behavioural evals against a deployed agent (creates + deletes temp accounts)  # scaffold:agent
EVAL_BASE_URL=https://app.example.com python3 evals/run.py --group tools --verbose  # scaffold:agent
```

CI (`.github/workflows/ci.yml`) runs backend tests, the secret scan, frontend tests + build,
Playwright e2e, the backend suite against a real MongoDB replica set, and a production compose smoke
test (Caddy → backend + frontend) on every push/PR. See [`docs/deploy.md`](./docs/deploy.md).

<!-- scaffold:starter:start -->
## Scaffolding a new app

Three ways to reuse this starter, from lightest to most automated:

```sh
# 1) Deterministic script: copy + rename + optionally remove integrations, in one command
./scripts/scaffold.sh --name "Acme Tracker" --slug acme-tracker --domain app.acme.example \
    --dest ../acme-tracker [--remove calendar,push,agent,admin,analytics,oauth] \
    [--git-init --git-name "Your Name" --git-email "you@users.noreply.github.com"]
(cd ../acme-tracker && ./scripts/check.sh)

# 2) Copier: same result, with answers saved in .copier-answers.yml so you can pull starter fixes later
pipx install copier          # or: uv tool install copier
copier copy --trust . ../acme-tracker
#   later, from ../acme-tracker (or after tagging a new starter release):
copier update --trust

# 3) Coding-agent skill: point your agent at SKILL.md
#    "Use the agentic-app-starter skill to scaffold a new app called Acme Tracker in ../acme-tracker."
```

What `scripts/scaffold.py` does (also run by the Copier task, so both paths stay identical):

- **Renames** every placeholder: the env prefix (`STARTER_` → `ACME_`), app/package/slug
  (`agentic-app-starter` → `acme-tracker`, display name `Starter` → `Acme Tracker`), Compose
  project/volume/images, Droplet directory, backup names, SSH key alias, MongoDB database name,
  browser storage keys, the `app.example.com` domain placeholder and the Python module path. The
  Agent Engine workspace keeps its generic names (`agents/app-agent`, module `agent_app`) so template
  updates never have to move files.
- **Removes integrations** you do not need (`--remove`): deletes their files and strips every marked
  line/block (routes, DI wiring, indexes, UI, tests, e2e steps, CI checks, env docs) using
  `scaffold:<integration>` markers embedded in the source. Removing `oauth` also removes the Google
  Calendar connection.
- **Drops starter-only tooling** (`SKILL.md`, `skills/`, `copier.yml`, `scripts/scaffold.sh`) from the
  generated app; `scripts/scaffold.py` stays so `copier update` can re-run the same normalisation.
- **Verifies** that no starter placeholders remain and reports anything it could not rename.

`SKILL.md` + [`skills/references/`](./skills/references/) document the full checklist (OAuth setup,
Agent Engine deploy, VAPID keys, Droplet + CI/CD, evals, secret scan) that `./scripts/check.sh` and
the generated app's docs build on.

### Pulling starter improvements into an app

- **Copier apps** (created with `copier copy`): `copier update --trust` from the app directory. Copier
  3-way-merges the new starter version and re-runs the scaffold task; resolve conflicts in files you
  rewrote heavily (expected in domain code/UI), infra files usually merge cleanly. If you removed
  integrations, new template code referencing them may need the same removal — check the leftover
  report printed by the task. Commit `.copier-answers.yml`.
- **Plain git apps** (created with `scaffold.sh` or cloned): keep the starter as an `upstream` remote
  (`git remote add starter https://github.com/yeray-diaz/agentic-app-starter.git`) and cherry-pick or
  merge specific fixes (`git cherry-pick <sha>` / `git merge starter/main`). History is unrelated to the
  starter, so expect conflicts only in files that still resemble the starter.
- **Contributing to the starter:** code owned by an optional integration must be tagged with
  `scaffold:<integration>` markers (see the docstring in `scripts/scaffold.py`) so generated apps can
  drop it cleanly. Run `python3 -m pytest -q scripts/tests` (run by `./scripts/check.sh` and CI) or
  generate a sample app and run its `./scripts/check.sh` before pushing.

<!-- scaffold:starter:end -->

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
