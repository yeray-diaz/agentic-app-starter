---
name: agentic-app-starter
description: Scaffold a new production-grade agentic full-stack app from the agentic-app-starter repository — FastAPI backend with accounts, tenancy, admin, analytics, push and a generic LangGraph agent on Atlas Agent Engine, plus a TanStack Start frontend and a Docker/Caddy deploy. Use when asked to create, rename, customize, extend, or deploy a new app based on this starter.
---

# Agentic App Starter — scaffold a new production app

This skill turns the `agentic-app-starter` repository into a **new, renamed, production-ready
application**. It is command-oriented: run the commands, keep the tests green, never commit secrets.

## When to use

- "Create a new app from the starter called **Acme**…"
- "Rename this starter to my product and remove the calendar/push/agent pieces I don't need."
- "Set up Google/Apple OAuth, Atlas Agent Engine, VAPID keys and a Droplet deploy for this app."
- "Replace the example `items` resource with my domain model."

## Inputs

Ask the user at most **3** questions, then proceed with sensible defaults:

1. **App name** (display, e.g. `Acme`) → derive slug `acme`, Python package `acme`, env prefix
   `ACME_`, Compose project `acme`, domain `app.acme.example` if none given.
2. **What to keep** (default: everything): auth/OAuth, admin console, analytics, push reminders,
   Google Calendar, agent. Ask if any should be removed.
3. **Domain model** (default: keep the example `items` resource and tell the user how to replace it).

Never ask for secrets. If OAuth / Atlas / Droplet credentials are needed, instruct the user which
values to put where; do not request them in chat.

## Golden rules

- **Copy first.** Never edit the starter repository while scaffolding a new app. Copy it to the
  destination directory, then work there.
- **No secrets in git.** Only placeholder values in `.env.example` files. Real `.env`, keys and state
  stay on the server / in the secret manager. Run `./scripts/verify-no-secrets.sh` before every commit.
- **Public git identity.** Configure local `user.name` / `user.email` only (e.g. the user's GitHub
  noreply address); never expose a personal email in commits.
- **Green before done.** `./scripts/check.sh` (backend tests, evals/agent offline tests, frontend
  tests + build, prerender checks, secret scan, e2e when servers are up) must pass. Run live evals if
  the agent is deployed.
- **Don't deploy or create cloud resources without explicit confirmation.** Preparing scripts/env
  is fine; running `provision-droplet.sh`, `deploy-droplet.sh`, `agentengine deploy`, `gh repo create`
  or any paid API requires the user's go-ahead.

## Phase 0 — Prepare the new repository

```sh
SRC=/path/to/agentic-app-starter          # this repo
DEST=../acme                              # destination (empty or new)
SLUG=acme; NAME=Acme; PREFIX=ACME         # chosen names

mkdir -p "$DEST"
rsync -a \
  --exclude '.git/' --exclude '**/node_modules/' --exclude '**/.venv/' --exclude '**/__pycache__/' \
  --exclude 'frontend/.output/' --exclude 'frontend/.nitro/' --exclude 'frontend/.tanstack/' \
  --exclude 'backend/data/' --exclude 'backend/.pytest_cache/' --exclude 'agent-engine/**/.agentengine/' \
  --exclude 'evals/reports/' --exclude '.env' --exclude '**/.env' --exclude '.DS_Store' \
  "$SRC"/ "$DEST"/
cd "$DEST"
git init -b main
git config user.name "<GitHub display name>"
git config user.email "<id>@users.noreply.github.com"
```

## Phase 1 — Rename & re-brand

Decide and apply consistently (see [`docs/customization.md`](docs/customization.md) §1 for the file
map):

- Env prefix: `STARTER_` → `${PREFIX}_` (backend, tests, compose, Caddyfile, cloud-init, scripts,
  workflows, `frontend/vite.config.ts` `STARTER_API`, `.env.example`s, agent README, evals README, docs).
- Product name: `agentic-app-starter` → `$SLUG`, `Starter` → `$NAME` (Brand, Landing, login, legal,
  manifest, sw, robots, sitemap, SEO/legal config, docs, tests, e2e).
- Agent Engine workspace: `agent-engine/agents/starter-agent` → `agents/$SLUG-agent`, module
  `agent_starter_agent` → `agent_${SLUG}_agent`, `pyproject.toml`, `agent.yaml`, offline tests,
  evals schema path, `agent_sessions` id prefix (`st-` → e.g. `${SLUG}-`).
- Compose: `name`, volume, image names; Droplet dir `/opt/$SLUG`; backup prefixes `$SLUG-` (scripts,
  cloud-init cron/logrotate, `verify-no-secrets.py` denylist if you add your own identifiers).
- Frontend package name `$SLUG-frontend`; localStorage keys `starter:*` → `$SLUG:*` (keep the old
  keys only if you need migration).
- Analytics event names: if you rename `item_*` events, update BOTH
  `backend/app/services/analytics.py` and `frontend/src/lib/analytics.ts` (offline test asserts they
  match) and the seeded e2e/CI checks that reference them (`item_created` etc. are fine to keep).

Prefer a scripted replacement over hand edits, but **review the diff**:

```sh
# Preview every occurrence first
rg -n 'STARTER_|agentic-app-starter|starter-agent|Starter|starter:|starter-shell|st-' \
  --glob '!frontend/package-lock.json' --glob '!**/node_modules/**' --glob '!docs/**' --glob '!SKILL.md' -l
# Example (macOS): sed -i '' 's/STARTER_/ACME_/g' <files>   — repeat per pattern, then fix docs by hand
```

Do not blindly replace words inside `starter`-unrelated contexts (e.g. `evals` "Starter agent"
labels are fine to rename, but `start` / "getting started" must stay). After renaming, run
`rg -n 'STARTER_|agentic-app-starter' --glob '!**/node_modules/**' --glob '!frontend/package-lock.json'`
and expect only intentional matches (e.g. this skill file if kept).

## Phase 2 — Remove unused integrations

Follow the table in [`docs/customization.md`](docs/customization.md) §3. Summarised:

- **Calendar**: delete `services/google_calendar.py`, `routers/calendar.py`, calendar branches in
  `services/oauth.py` + `routers/auth.py` (`_finish_oauth`, `state_intent`), `services/crypto.py`,
  `tests/test_calendar.py`; frontend `GoogleCalendarSettings.tsx` + test, API/schema methods,
  `settings.tsx` usage, calendar entry in `agent/context.py`; env docs for `*_GOOGLE_*`/`*_TOKEN_KEY`.
- **Push**: delete `services/reminders.py`, `routers/push.py`, collections/indexes
  (`notification_prefs`, `push_subscriptions`), lifespan reminder loop, `tests/test_push.py`,
  `pywebpush` dep; frontend `PushSettings.tsx` + test, `lib/push.ts` + test, API/schema methods,
  `notifications.ts` if unused, `settings.tsx`; VAPID script/keys and env docs.
- **Agent**: delete `services/agent/`, `routers/agent.py`, wiring in `main.py`/`dependencies.py`,
  agent collections/indexes, `agent-engine-sdk-memory` dep, `tests/test_agent.py`; frontend
  `AgentPanel.tsx`, agent API/schema methods, `Dashboard.tsx` usage, status card in settings,
  `evals/` + `agent-engine/` + `.github/workflows/evals.yml`; env docs.
- **Admin**: delete `services/admin.py`, `routers/admin.py`, `admin_access.py`, `require_admin`,
  `isAdmin` in `/api/auth/me`, `tests/test_admin.py`; frontend `routes/admin.tsx`, TopBar link,
  API methods; `*_ADMIN_EMAILS`, uptime admin checks, e2e admin block.
- **Analytics**: delete `services/analytics.py`, `routers/analytics.py`, `analytics_events` + TTL
  index, cleanup block in `auth.delete_account`, `tests/test_analytics.py`; frontend `lib/analytics.ts`
  + test, `track()` calls, `PageviewTracker`, privacy toggle; `*_ANALYTICS_*`, `analytics-report.sh`,
  Caddy zone, e2e/CI ingestion checks, privacy-policy analytics paragraph.
- **OAuth**: delete `services/oauth.py`, OAuth routes/dev pages in `routers/auth.py`, `oauth_states`,
  `tests/test_oauth.py`; frontend `OAuthButtons.tsx` + test, OAuth hash/error handling in
  `routes/login.tsx`; OAuth env docs; adjust legal text.

After each removal: `cd backend && .venv/bin/python -m pytest -q` (or `./scripts/check.sh` at the end).

## Phase 3 — Replace the example domain (`items`)

Use the 11-step checklist in [`docs/customization.md`](docs/customization.md) §2: models → collections
+ indexes → use case → router → DI/main → maintenance → analytics names/paths → admin counts → agent
snapshot/tools/prompts (mirror in `agent-engine` tool_schema + `system_message`) → frontend
Dashboard/API/schemas → tests, evals cases and e2e. Keep the patterns:

- Use cases receive `Repo` + `Clock` via FastAPI DI and raise `DomainError` subclasses.
- Every user-owned collection is tenant-scoped by the repository (never pass `userId` manually).
- Publish a bus event for each mutation and add an audit/analytics event name where useful.
- Keep `agent` tools limited to what the UI can do; destructive actions need explicit confirmation.
- Update `evals/run.py` (`ALL_TOOLS` / check helpers if needed), `evals/cases.json`, and
  `agent-engine/tests/test_offline.py`.

## Phase 4 — Generate env & secrets locally

```sh
cd "$DEST"
./scripts/generate-secrets.sh            # prints STARTER_API_TOKEN, STARTER_AGENT_TOOL_SECRET, STARTER_ANALYTICS_TOKEN, STARTER_TOKEN_KEY (now PREFIX_*)
# VAPID keys (optional push reminders) — venv created in Phase 8 or now:
cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/generate-vapid-keys.py
cd ..
```

- Keep generated values out of git: put them in `.env` locally (chmod 600) and in
  `/opt/$SLUG/.env` on the server.
- `.env.example` (root) and `backend/.env.example` keep **placeholders only** — update comments for
  removed integrations; never paste real values there.
- `STARTER_APP_URL` (now `PREFIX_APP_URL`) drives OAuth redirects, CORS and the default tool callback
  endpoint: set it to `https://<domain>` in production.

## Phase 5 — OAuth (Google / Apple)

Full details in [`skills/references/oauth-setup.md`](skills/references/oauth-setup.md). In short:

- **Google**: OAuth consent screen → Web application client → redirect URI
  `https://<domain>/api/auth/oauth/google/callback`. Env: `PREFIX_GOOGLE_CLIENT_ID`,
  `PREFIX_GOOGLE_CLIENT_SECRET`, `PREFIX_GOOGLE_REDIRECT_URI`. Optional Calendar: enable the Google
  Calendar API + `calendar.readonly` scope on the same consent screen.
- **Apple**: Services ID with domain + return URL
  `https://<domain>/api/auth/oauth/apple/callback`, Sign in with Apple key (.p8). Env:
  `PREFIX_APPLE_CLIENT_ID` (Services ID), `PREFIX_APPLE_TEAM_ID`, `PREFIX_APPLE_KEY_ID`,
  `PREFIX_APPLE_PRIVATE_KEY_PATH` or `PREFIX_APPLE_PRIVATE_KEY`, `PREFIX_APPLE_REDIRECT_URI`.
- **Local check without credentials**: `PREFIX_OAUTH_DEV=1` (never with `PREFIX_REQUIRE_AUTH=1`,
  never in production). Exercise the dev consent page in the login flow; the e2e smoke does this too.
- Remember the linking behaviour: verified provider emails only auto-link into provider-verified
  accounts; password accounts get `account_exists` by design (pre-hijack guard). Do not remove it.

## Phase 6 — Atlas Agent Engine (if kept)

Full details in [`skills/references/agent-engine.md`](skills/references/agent-engine.md).

```sh
cd agent-engine/agents/$SLUG-agent          # renamed from starter-agent
agentengine agent validate
agentengine secret set LLM_API_KEY --scope workspace
agentengine secret set LLM_BASE_URL --scope workspace      # e.g. https://api.openai.com/v1 or https://openrouter.ai/api/v1
agentengine secret set LLM_MODEL --scope workspace
# Memory service (project scope): MONGODB_URI + VOYAGE_API_KEY, then:
agentengine memory configure --context <agent-engine-project-id> && agentengine memory apply
# Edit agent.yaml: network.egress fqdn app.example.com → your domain, then:
agentengine build && agentengine deploy
```

Backend env: `PREFIX_AGENT_ENGINE_PROJECT_ID`, `_WORKSPACE_ID`, `_CLIENT_ID`, `_CLIENT_SECRET`,
`_BASE_URL` (optional), `PREFIX_AGENT_TOOL_SECRET` (generated), `PREFIX_AGENT_TOOL_ENDPOINT`
(usually `https://<domain>/api/agent/tool`), `PREFIX_LLM_MODEL` (display only),
`PREFIX_AGENT_ENGINE_MEMORY=0` if you skip the memory service. Verify:
`GET /api/agent/status` → `{"mode":"llm",...}`, dashboard agent panel works, and
`python3 evals/run.py --base-url https://<domain> --group tools --verbose` passes. Only deploy if
the user confirmed the Agent Engine project/workspace.

## Phase 7 — Frontend branding & pages

- `frontend/src/lib/legal.ts`, `lib/seo.ts`, `components/Brand.tsx`, `components/Landing.tsx`,
  `routes/privacy.tsx`, `routes/terms.tsx`, `public/{manifest.webmanifest,sw.js,robots.txt,sitemap.xml,favicon.svg,icon-*.png,apple-touch-icon.png}`.
- Replace template legal text with reviewed copy for your jurisdiction; don't claim legal compliance
  you don't have.
- Theme: edit tokens in `frontend/src/styles/app.css` first; keep `.glass`/`.btn`/`.pill`/`.input`
  primitives or replace them everywhere consistently.
- Adjust `Landing.tsx` feature copy and the dashboard copy in `Dashboard.tsx` / `AgentPanel.tsx`.
- Update `e2e/smoke.mjs` and `scripts/check.sh` prerender greps if headings/landing text changed.

## Phase 8 — Verify locally

```sh
cd "$DEST"
# 1) Backend deps + tests
cd backend && .venv/bin/pip install -r requirements.txt mongomock==4.3.0 && .venv/bin/python -m pytest -q && cd ..
# 2) Evals harness + agent offline tests
backend/.venv/bin/python -m pytest -q evals/test_runner.py agent-engine/tests
# 3) Frontend deps + tests + build
cd frontend && npm install && npm test && npm run build && cd ..
# 4) Secret scan
./scripts/verify-no-secrets.sh
# 5) E2E (servers in background; dev OAuth + admin allowlist for the full flow)
(cd backend && PREFIX_DATA_DIR=/tmp/$SLUG-e2e PREFIX_OAUTH_DEV=1 PREFIX_ADMIN_EMAILS=e2e-admin@example.com \
   .venv/bin/python -m uvicorn app.main:app --port 8000 &)
(cd frontend && npm run dev &)
E2E_REQUIRE_ADMIN=1 node e2e/smoke.mjs
# 6) Everything at once (creates the venv/user env itself if present): ./scripts/check.sh
```

Fix failures before continuing. If you removed analytics events or changed landing copy, update the
tests/e2e/CI checks that reference them (don't delete assertions just to make them pass).

## Phase 9 — Deploy (only with explicit confirmation)

Runbook: [`skills/references/deploy-runbook.md`](skills/references/deploy-runbook.md). Checklist:

```sh
# Droplet + DNS
DO_SSH_KEY=<fingerprint> DO_NAME=$SLUG ./scripts/provision-droplet.sh
# point <domain> A record at the IP, wait: ssh root@<ip> 'cloud-init status --wait'
./scripts/deploy-droplet.sh <ip>         # first run creates /opt/$SLUG/.env and exits
# edit /opt/$SLUG/.env: PREFIX_DOMAIN, PREFIX_APP_URL=https://<domain>, PREFIX_REQUIRE_AUTH=1,
#   PREFIX_ADMIN_EMAILS=<owner>, generated secrets, OAuth/Agent/VAPID/Mongo values
./scripts/deploy-droplet.sh <ip>         # builds + starts, waits for health
curl -fsS https://<domain>/api/ready
# Backups: install age, create /opt/$SLUG/.backup-env + .backup-age-key (chmod 600) — see docs/deploy.md
# GitHub: create repo, push main; set secrets DROPLET_HOST, DROPLET_SSH_KEY (+ DROPLET_USER if not root,
#   DROPLET_KNOWN_HOSTS optional) and variables APP_URL, EVAL_BASE_URL
```

## Phase 10 — Final checks

```sh
./scripts/verify-no-secrets.sh
git status --short                       # no .env, data, node_modules, .output, secrets
git add -A && git commit -m "Initial $NAME app from agentic-app-starter"
git log -1 --format='%an <%ae>'          # must be the public/noreply identity
```

Report to the user: what was renamed, what was removed, env values still needed (names only, never
values), test/eval results, and anything left as a follow-up (custom domain, legal review, live
deploy, Agent Engine deploy).

## Reference files

- [`docs/customization.md`](docs/customization.md) — full rename map, domain replacement checklist, integration removal table.
- [`skills/references/customization-checklist.md`](skills/references/customization-checklist.md) — tick-box rename/removal commands.
- [`skills/references/oauth-setup.md`](skills/references/oauth-setup.md) — Google + Apple OAuth, redirect URIs, dev mode, troubleshooting.
- [`skills/references/agent-engine.md`](skills/references/agent-engine.md) — Agent Engine deploy, secrets, payload contract, adding tools, memory.
- [`skills/references/deploy-runbook.md`](skills/references/deploy-runbook.md) — Droplet, env, CI/CD, backups, restore, verification.
- [`docs/architecture.md`](docs/architecture.md), [`docs/setup.md`](docs/setup.md), [`docs/security.md`](docs/security.md), [`docs/deploy.md`](docs/deploy.md).
