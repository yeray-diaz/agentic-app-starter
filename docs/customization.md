# Customization guide

The starter is meant to be copied and renamed. In the starter repo, `./scripts/scaffold.sh --dest <dir>`
(or `copier copy`) performs sections 1–3 automatically; this page explains what changes, where the
coupling points are, and how to keep the template clean when you extend it.

## 1. Rename the app

Pick your app name (e.g. **Acme**), slug (`acme`), Python package (`acme`), frontend package
(`acme-frontend`), env prefix (`ACME_`) and Compose project name (`acme`). Then update:

| What | Files |
|------|-------|
| App name / service label / version | `backend/app/config.py` (`APP_NAME`, `APP_VERSION`) |
| Env prefix `STARTER_` → `ACME_` | `backend/app/**` (every `STARTER_` occurrence), `backend/tests/**`, `backend/.env.example`, root `.env.example`, `compose.yaml` (choose new var names in the interpolation), `deploy/Caddyfile` (`{$STARTER_DOMAIN}`), `deploy/cloud-init.yaml`, `scripts/*.sh`, `scripts/verify-no-secrets.py`, `.github/workflows/*.yml`, `frontend/vite.config.ts` (`STARTER_API`), `evals/README.md`, `agent-engine/README.md`, docs |
| Context var names `starter_*` (optional) | `backend/app/tenancy.py`, `repository.py`, `request_context.py` |
| Compose project / volume / images | `compose.yaml` (`name`, volume key `data`, image names), `scripts/backup-data.sh` (`VOLUME`), `scripts/remote-up.sh`, `.github/workflows/ci.yml` (`IMAGE_PREFIX`, rsync paths, `/opt/agentic-app-starter` → `/opt/<slug>`), `deploy/cloud-init.yaml` (`/opt/agentic-app-starter`, cron/logrotate names) |
| Droplet directory default | `scripts/*.sh` (`REMOTE_DIR`), `docs/deploy.md`, `.env.example` comments |
| Frontend brand / SEO / legal | `frontend/src/components/Brand.tsx`, `Landing.tsx`, `TopBar.tsx`, `LegalLayout.tsx`, `routes/login.tsx`, `routes/__init__/*` text, `src/lib/seo.ts` (`SITE_URL`, `SITE_NAME`, titles), `src/lib/legal.ts`, `public/manifest.webmanifest`, `public/sw.js`, `public/robots.txt`, `public/sitemap.xml`, `public/favicon.svg` + icons, `src/routes/privacy.tsx`, `terms.tsx` |
| Agent Engine names | Generic by design: `agent-engine/agents/app-agent/` and module `agent_app` need no rename (optionally rename and update `pyproject.toml`, `agent.yaml`, `agent-engine/tests/test_offline.py`, `evals/test_runner.py`). Optional: `backend/app/services/agent/remote.py` session prefix (`st-`), docs, `agent-engine/README.md`. |
| Docs / skill | `README.md`, `docs/*.md`, `SKILL.md`, `skills/references/*` |

Useful commands:

```sh
# See every place the placeholder prefix/name appears
rg -n 'STARTER_|agentic-app-starter|Starter|starter:' --glob '!frontend/package-lock.json' --glob '!**/node_modules/**'
# After renaming env vars, verify no stale references remain
rg -n 'STARTER_' backend frontend scripts deploy .github agent-engine evals
```

Renaming the env prefix is mechanical but touches tests: `backend/tests/conftest.py` deletes
optional keys per test, so add/rename keys there. Run `./scripts/check.sh` afterwards.

## 2. Replace the example domain (`items`)

`items` is a deliberately tiny resource that exercises the whole stack: model → repository → use case
→ router → domain events → analytics event → agent tool → frontend dashboard → evals. To replace it
with your domain (say `projects`):

1. **Models** (`backend/app/models.py`): replace `ItemIn`/`ItemUpdate`/`Item` with `Project*`
   (keep validators + bounded fields).
2. **Repository collections** (`backend/app/db.py`): replace `"items"` with your collection names in
   `COLLECTIONS` and add indexes in `MongoStore.ensure_indexes`.
3. **Use cases**: replace `backend/app/services/items.py` with `projects.py`; keep the pattern
   (constructor takes `Repo` + `Clock`, raises `DomainError` subclasses, publishes bus events,
   `stats()` accepts an optional `today` for snapshot consistency).
4. **Router**: replace `backend/app/routers/items.py`; keep the router-level
   `dependencies=[Depends(require_principal)]` so tenant context is bound. Register it in
   `backend/app/main.py` and add DI providers in `backend/app/dependencies.py`.
5. **Maintenance**: update `EXPORT_EXCLUDED` / `KEEP_ON_RESET` only if you add new collections.
6. **Analytics**: rename `item_created/completed/deleted` in `backend/app/services/analytics.py`
   and `frontend/src/lib/analytics.ts` (the offline test asserts they match). Update
   `_clean_path` in analytics if you have dynamic routes (e.g. `/projects/<id>` → `/projects/:id`).
7. **Admin**: update `services/admin.py` counts/user usage (`items`), `routes/admin.tsx` stats.
8. **Agent**: update `backend/app/services/agent/context.py` (snapshot), `prompts.py` (`TOOLS`),
   `tools.py` (implementations/audit); mirror the schema in
   `agent-engine/agents/<agent>/src/.../tool_schema.py`; update `system_message.py`; update
   `evals/run.py` (`ALL_TOOLS`) and `evals/cases.json`.
9. **Push reminders**: `services/reminders.py` `_pending_items` / `reminder_payload`.
10. **Frontend**: replace `components/Dashboard.tsx` item UI and `lib/api.ts` item methods +
    `lib/schemas.ts` `ItemSchema`; add routes/components for your domain. Keep `/api` typed through
    zod and invalidate query keys after mutations.
11. **Tests**: replace `backend/tests/test_items.py` with domain tests (CRUD, validation, tenant
    isolation, events); update `test_maintenance.py`, `test_admin.py`, `test_analytics.py`,
    `test_agent.py`, `test_push.py`, `test_di.py`, `evals/cases.json`, `e2e/smoke.mjs`.

Anything not needed (calendar, push, agent, analytics, admin) can be removed independently — see
the next section.

## 3. Remove integrations you do not need

| Remove | Backend | Frontend | Ops / other |
|--------|---------|----------|-------------|
| Google Calendar | `services/google_calendar.py`, `routers/calendar.py`, calendar OAuth helpers in `services/oauth.py` + `routers/auth.py` (`_finish_oauth` intent branch), `services/crypto.py`, `context.py` calendar key, `test_calendar.py`, deps in requirements (cryptography is still needed by PyJWT[crypto] for Apple) | `components/GoogleCalendarSettings.tsx` + test, `api.ts` calendar methods, `schemas.ts` calendar schemas, remove from `settings.tsx` | `STARTER_GOOGLE_CLIENT_*` comments in env docs, `STARTER_TOKEN_KEY`, calendar tests |
| Web Push | `services/reminders.py`, `routers/push.py`, `notification_prefs`/`push_subscriptions` collections + indexes, loop in `main.py` lifespan, `test_push.py`, `pywebpush` in requirements | `components/PushSettings.tsx` + test, `lib/push.ts` + test, `lib/notifications.ts` (optional), `api.ts` push methods, `schemas.ts`, `settings.tsx` | VAPID script/keys, `backup`/`restore` unaffected, `sw.js` push handlers (optional) |
| Agent | `services/agent/` (whole package), `services/workflows.py`, `routers/agent.py`, `routers/workflows.py`, agent DI/router wiring, `agent_sessions`/`agent_messages`/`agent_notes`/`agent_insights`/`agent_tool_calls` collections + indexes, `agent-engine-sdk-memory` in requirements, `test_agent.py` | `components/AgentPanel.tsx`, agent methods in `api.ts`/`schemas.ts`, agent insight invalidation in `query.ts` (`agent-insight:` special case) can be simplified, agent card in `PushSettings.tsx`, `Dashboard.tsx` usage | `agent-engine/`, `evals/test_runner.py` + `cases.json` (or keep offline-only), `agent-engine/tests`, `.github/workflows/evals.yml`, `STARTER_AGENT_*` env docs, `STARTER_TOKEN_KEY` fallback usage, e2e admin/agent text expectations |
| Admin console | `services/admin.py`, `routers/admin.py`, `admin_access.py`, `require_admin`, `/api/auth/me` `isAdmin`, `test_admin.py` | `routes/admin.tsx`, `TopBar` admin link, `api.ts` admin methods | `STARTER_ADMIN_EMAILS`, uptime check for `/api/admin/*`, e2e admin block |
| Analytics | `services/analytics.py`, `routers/analytics.py`, `analytics_events` collection/indexes, `test_analytics.py`, account-deletion cleanup block | `lib/analytics.ts` + test, `track()` calls, `PageviewTracker` in `__root.tsx`, privacy toggle in `settings.tsx` | `STARTER_ANALYTICS_*`, `scripts/analytics-report.sh`, Caddy analytics zone, CI/e2e ingestion checks, privacy policy text |
| OAuth social sign-in | `services/oauth.py`, OAuth routes in `routers/auth.py`, `oauth_states`, `test_oauth.py`, `PyJWT` only if used elsewhere | `components/OAuthButtons.tsx` + test, OAuth error handling/hash token in `routes/login.tsx` | Google/Apple env docs, legal text |

After removals, run `./scripts/check.sh`, `./scripts/verify-no-secrets.sh`, and (if the agent
remains) the live evals.

## 4. Branding & design tokens

- Theme tokens live in `frontend/src/styles/app.css` (`--bg`, `--indigo`, `--violet`, `--fuchsia`,
  `--line`, …) plus the `.glass`/`.btn`/`.pill`/`.input` primitives. Change the variables first; most
  of the look follows.
- Brand mark: `frontend/src/components/Brand.tsx`, `public/favicon.svg`, `public/icon-192.png`,
  `public/icon-512.png`, `public/apple-touch-icon.png`. Generate icons with any tool; keep the
  manifest and `index.html` references consistent.
- SEO/OG metadata: `frontend/src/lib/seo.ts` (`SITE_URL`, titles, description, `OG_IMAGE`).
- Legal pages: `frontend/src/routes/privacy.tsx`, `terms.tsx` and `frontend/src/lib/legal.ts`.
- Service worker cache name: `public/sw.js` (`CACHE = 'starter-shell-v1'`) — bump it when shipping
  breaking shell changes.
- localStorage keys: `starter:token`, `starter:vid`, `starter:analyticsOptOut`,
  `starter:notifyPrefs` (search for `starter:` in `frontend/src`).

## 5. Database & scaling choices

- **JSON store** (default): zero setup, single process. Good for local dev and small single-Droplet
  deployments. Backups via `scripts/backup-data.sh` (volume tar).
- **MongoDB**: set `MONGODB_URI` + `MONGODB_DB`. Enables multi-worker/multi-instance API processes,
  TTL indexes for analytics, real multi-document transactions (replica set / Atlas). Backups via
  `mongodump`. Remember to move rate limiting out of process and run a single reminder scheduler if
  you scale out.
- **PostgreSQL** is not included; the repository abstraction (`app/repository.py`) is the single
  place to add another store implementation if you prefer one.

## 6. Environment naming

If you keep the `STARTER_` prefix, only the values change per deployment. If you rename it (e.g.
`ACME_`), do a global replace across `backend/`, `frontend/vite.config.ts`, `scripts/`, `deploy/`,
`.github/workflows/`, `compose.yaml`, `.env.example`, `agent-engine/README.md`, `evals/README.md`
and the docs, then run the test suite. The secret scanner's denylist lives in
`scripts/verify-no-secrets.py`; keep it (it prevents accidentally importing identifiers from any
source project) and add your own real domain/email patterns if useful.

## 7. Scaffold markers & keeping the template updateable

Generated apps are produced by `scripts/scaffold.py` (also run by the Copier task). It strips
`scaffold:<integration>` markers and renames placeholders in one deterministic pass, so anything in
the template that belongs to an optional integration (`analytics`, `admin`, `agent`, `calendar`,
`push`, `oauth`) must be tagged. Write `<integration>` literally in docs — a marker only counts when
the line is exactly a comment containing `scaffold:<integration>` with a real integration name
(`analytics`, `admin`, `agent`, `calendar`, `push`, `oauth` or `starter`).

Python / YAML / shell / env / TS comments:

```text
from .routers import analytics  # trailing comment: "# scaffold:<integration>" drops this line when removed
# block form: a comment line "# scaffold:<integration>:start", then the block, then "# scaffold:<integration>:end"
```

TSX / JSX:

```text
// TS/JS single line:   // scaffold:<integration>
<PushSettings /> {/* trailing marker on a JSX line: {/* scaffold:<integration> */} */}
// block form in JSX:   {/* scaffold:<integration>:start */}  ...  {/* scaffold:<integration>:end */}
```

Markdown uses HTML comments: a line `<!-- scaffold:<integration>:start -->` … `<!-- scaffold:<integration>:end -->`,
or a trailing `<!-- scaffold:<integration> -->` on a table row or code-block line.
`scaffold:starter` blocks and the starter-only tooling listed at the top of `scripts/scaffold.py`
exist only in the starter repo and are always removed. Keep markers balanced: `scripts/tests/test_scaffold.py` (run by `./scripts/check.sh`
and CI in the starter repo) checks balance, generates sample apps with and without every integration
and asserts that no leftover placeholders or markers remain.

Rules for contributors:

- Put integration-owned imports, routes, DI providers, indexes, tests, e2e steps, CI checks and env
  examples behind markers; keep code shared by every configuration unmarked.
- Do not rename template paths in the scaffold task (Copier's 3-way merge re-adds renamed source
  paths on `copier update`). Generic template names like `agents/app-agent` / `agent_app` stay as-is.
- Template files owned by an integration must be listed in `INTEGRATION_PATHS` so removal deletes them;
  referencing files carry markers.
- Test the matrix before pushing: run `backend/.venv/bin/python -m pytest -q scripts/tests` and, for a
  full check, generate a sample app (`./scripts/scaffold.sh --dest /tmp/sample && cd /tmp/sample && ./scripts/check.sh`).
