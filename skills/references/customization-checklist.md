# Customization checklist

A command-oriented companion to [`docs/customization.md`](../../docs/customization.md) and
[`SKILL.md`](../../SKILL.md). Work in a **copy** of the starter.

Set these first:

```sh
SLUG=acme; NAME=Acme; PREFIX=ACME        # lowercase slug, display name, env prefix
DOMAIN=app.example.com                   # your domain (placeholder until DNS is ready)
```

## 0. Fast path (recommended)

```sh
# From the starter repo: copy + rename + optionally remove integrations in one deterministic step
./scripts/scaffold.sh --name "$NAME" --slug "$SLUG" --prefix "$PREFIX_" --domain "$DOMAIN" \
    --remove "<comma-separated integrations or all>" --dest "../$SLUG" --git-init \
    --git-name "<GitHub name>" --git-email "<id>@users.noreply.github.com"
(cd "../$SLUG" && ./scripts/check.sh)
# or: copier copy --trust <starter> "../$SLUG"   (then `copier update --trust` later)
```

The manual steps below are the reference for what the script does and for changes it does not cover.

## 1. Rename

```sh
# Where do the old names appear? (review before replacing)
rg -l 'STARTER_' backend frontend/vite.config.ts scripts deploy .github agent-engine evals .env.example compose.yaml docs README.md SKILL.md
rg -l 'agentic-app-starter|app-agent|Starter' --glob '!frontend/package-lock.json' --glob '!**/node_modules/**'

# Env prefix (example for macOS sed; use sed -i on Linux)
FILES=$(rg -l 'STARTER_' backend frontend/vite.config.ts scripts deploy .github agent-engine evals .env.example compose.yaml docs README.md SKILL.md)
sed -i '' "s/STARTER_/${PREFIX}_/g" $FILES
# Rename optional context vars in backend/app/{tenancy,repository,request_context}.py (starter_ → ${SLUG}_)
rg -n 'starter_' backend/app

# Agent Engine workspace keeps generic names (agents/app-agent, module agent_app) — nothing to move.
# Optional: keep the generic names; no rename needed. If you do rename them, update pyproject.toml,
# agent.yaml, agent-engine/tests/test_offline.py and evals/test_runner.py.
# Optional session id prefix: backend/app/services/agent/memory.py ("st-" → "${SLUG}-")

# Compose + Droplet paths
#   compose.yaml: name, volumes (starter_data), images (agentic-app-starter-*)
#   scripts/backup-data.sh: VOLUME default "<compose-name>_starter_data"
#   deploy/cloud-init.yaml + scripts/*.sh: /opt/agentic-app-starter → /opt/$SLUG, cron/logrotate/backup names
#   .github/workflows/ci.yml: IMAGE_PREFIX, rsync targets, /opt paths
#   scripts/verify-no-secrets.py: optional denylist additions for your identifiers

# Frontend keys / cache / manifest
rg -n "starter:|starter-shell" frontend/src frontend/public
```

Check for leftovers: `rg -n 'STARTER_|agentic-app-starter|app-agent' --glob '!frontend/package-lock.json' --glob '!**/node_modules/**'`.

## 2. Branding

- [ ] `frontend/src/lib/legal.ts`: entity, jurisdiction, contact email, effective date, site.
- [ ] `frontend/src/lib/seo.ts`: `SITE_URL`, name, titles, description, OG image.
- [ ] `frontend/src/components/Brand.tsx`, `Landing.tsx`, `TopBar.tsx`, `LegalLayout.tsx`, `routes/login.tsx`, `routes/privacy.tsx`, `routes/terms.tsx`.
- [ ] `frontend/public/{manifest.webmanifest,sw.js,robots.txt,sitemap.xml,favicon.svg,icon-192.png,icon-512.png,apple-touch-icon.png}`.
- [ ] `frontend/src/styles/app.css`: tokens + primitives (aura-glass look).
- [ ] `e2e/smoke.mjs` + `scripts/check.sh`: landing/prerender text checks match new copy.
- [ ] Root `README.md`, `LICENSE` copyright line, docs.

## 3. Remove unused integrations

For each integration to drop, delete the backend/frontend/ops pieces listed in
[`docs/customization.md`](../../docs/customization.md) §3, then run:

```sh
rg -n 'calendar|gcal|GoogleCalendar' backend frontend/src --glob '!**/node_modules/**'   # if calendar removed
rg -n 'push|VAPID|reminder' backend frontend/src                                     # if push removed
rg -n 'agent|Agent' backend/app frontend/src                                         # if agent removed
rg -n 'admin|Admin' backend/app frontend/src                                         # if admin removed
rg -n 'analytics|Analytics' backend frontend/src                                     # if analytics removed
rg -n 'oauth|OAuth|OAUTH' backend frontend/src                                       # if OAuth removed
```

Also update: `requirements.txt` (drop `pywebpush`, `PyJWT[crypto]`, `agent-engine-sdk-memory`,
`cryptography` as applicable), `*.env.example`, `compose.yaml` comments, `.github/workflows/ci.yml`
(remove admin/analytics assertions from the compose smoke if removed), `evals/*`, docs.

## 4. Replace the example domain

- [ ] `backend/app/models.py`, `db.py` (`COLLECTIONS` + indexes), `services/items.py` → your use case, `routers/items.py`, `dependencies.py`, `main.py`, `services/maintenance.py`, `services/admin.py`, `services/analytics.py`, `services/reminders.py` (`_pending_items`), `services/agent/{context,prompts,tools}.py`.
- [ ] Mirror agent tools in `agent-engine/agents/<agent>/src/.../tool_schema.py` + `system_message.py`.
- [ ] Frontend: `routes/index.tsx`/`components/Dashboard.tsx` (or new routes), `lib/api.ts`, `lib/schemas.ts`, analytics event names.
- [ ] Tests: `backend/tests/test_*.py`, `evals/run.py` (`ALL_TOOLS`, check helpers), `evals/cases.json`, `agent-engine/tests/test_offline.py`, `frontend/src/**/*.test.ts(x)`, `e2e/smoke.mjs`.

## 5. Secrets & env

- [ ] `./scripts/generate-secrets.sh` output only in server `.env` / secret manager (never committed).
- [ ] VAPID keys via `backend/.venv/bin/python backend/scripts/generate-vapid-keys.py` if push kept.
- [ ] `PREFIX_AGENT_TOOL_SECRET` = the generated ≥32-byte random value (never commit; only placeholders in examples).
- [ ] `PREFIX_TOKEN_KEY` set explicitly in production.

## 6. Done

```sh
./scripts/check.sh                      # secret scan + backend + evals/agent offline + frontend + prerender + e2e (if servers up)
./scripts/verify-no-secrets.sh
git status --short                      # clean of env/data/build artifacts
```
