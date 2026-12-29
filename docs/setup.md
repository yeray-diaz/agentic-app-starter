# Setup guide

## 1. Prerequisites

- Python 3.11+ (the Docker image uses 3.12; 3.13 works locally)
- Node 22+ and npm
- Optional: Docker (compose smoke test, real-Mongo integration test), `gh` CLI, `doctl` + an SSH key
  (only for deploying to a DigitalOcean Droplet), the `agentengine` CLI + an Atlas project (only for
  the agent)

## 2. Local development

```sh
# Backend
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env.local   # optional; the backend does NOT auto-load it — export variables or use a process manager
STARTER_OAUTH_DEV=1 STARTER_ADMIN_EMAILS=you@example.com \
  .venv/bin/python -m uvicorn app.main:app --reload --port 8000
```

- No `MONGODB_URI` → JSON store in `backend/data/` (delete that directory to start fresh). Use MongoDB
  Atlas (or a local replica set) for transactions, TTL indexes and multi-worker deployments.
- `STARTER_OAUTH_DEV=1` makes the Google/Apple buttons open a simulated consent page so you can test
  the OAuth flow (including account linking) without credentials. Never use it with
  `STARTER_REQUIRE_AUTH=1` — the backend refuses to start. Also set
  `STARTER_APP_URL=http://localhost:5173` (or your dev frontend URL): OAuth callbacks redirect to
  that origin, and the dev proxy does not rewrite the backend's own origin when you use other ports.
  In production `STARTER_APP_URL=https://<domain>` is required for the same reason.
- `STARTER_ADMIN_EMAILS=you@example.com` enables `/admin` + `/api/admin/*` for that account (empty
  = disabled).

```sh
# Frontend (second terminal)
cd frontend
npm install
npm run dev        # http://localhost:5173, proxies /api/* to 127.0.0.1:8000 (override with STARTER_API=...)
# SSR loaders call the backend directly too; if it is not on 127.0.0.1:8000 set STARTER_API_INTERNAL_URL=http://127.0.0.1:<port>
```

```sh
# Everything (secret scan, tests, build, prerender checks, e2e when servers are up)
./scripts/check.sh
```

Try it: open http://localhost:5173, register an account (or use the local-first workspace), add an
item, mark it done. Sign in as the admin account and open `/admin`.

## 3. Generate secrets

```sh
./scripts/generate-secrets.sh
# STARTER_API_TOKEN=...            static service token (optional; only if scripts need one)
# STARTER_AGENT_TOOL_SECRET=...    HS256 secret for the agent tool callback
# STARTER_ANALYTICS_TOKEN=...      protects GET /api/analytics/summary
# STARTER_TOKEN_KEY=...            Fernet key for third-party tokens at rest
```

Put these only in your server's `/opt/agentic-app-starter/.env` (chmod 600) or your secret manager.
`STARTER_AGENT_TOOL_SECRET` can be generated even if you do not deploy the agent yet. For VAPID keys
see section 6.

## 4. Social sign-in

The redirect URIs must match `STARTER_APP_URL` (production: `https://<STARTER_DOMAIN>/...`).

### Google

1. Google Cloud Console → **APIs & Services → OAuth consent screen**: configure the app name, support
   email, authorised domains (`<your-domain>`), scopes `openid`, `email`, `profile` (and
   `.../auth/calendar.readonly` if you want the Calendar integration).
2. **Credentials → Create credentials → OAuth client ID → Web application**.
   - Authorised JavaScript origins: `https://<your-domain>` (plus `http://localhost:5173` for dev if
     you use real Google credentials locally).
   - Authorised redirect URIs: `https://<your-domain>/api/auth/oauth/google/callback`.
3. Set on the server:
   ```sh
   STARTER_GOOGLE_CLIENT_ID=<client-id>.apps.googleusercontent.com
   STARTER_GOOGLE_CLIENT_SECRET=<client-secret>
   STARTER_GOOGLE_REDIRECT_URI=https://<your-domain>/api/auth/oauth/google/callback
   ```
4. Optional Google Calendar (read-only): enable **Google Calendar API** in the same project and add
   the scope `https://www.googleapis.com/auth/calendar.readonly` to the consent screen. The same
   OAuth client and callback URI are used; the backend marks the flow with `intent=calendar` in the
   OAuth state. If the API is disabled, Settings shows a link to enable it and no reconnect is needed.

### Apple

1. Apple Developer → **Certificates, Identifiers & Profiles**:
   - Create an **App ID** (if needed) and a **Services ID** (this is `STARTER_APPLE_CLIENT_ID`, e.g.
     `com.example.starter.web`). Configure **Sign in with Apple** → Domains: `<your-domain>`, Return
     URLs: `https://<your-domain>/api/auth/oauth/apple/callback`.
   - Create a **Key** with Sign in with Apple enabled; download the `.p8` once (this is
     `STARTER_APPLE_KEY_ID` + the private key).
2. Set on the server:
   ```sh
   STARTER_APPLE_CLIENT_ID=com.example.starter.web
   STARTER_APPLE_TEAM_ID=<10-char team id>
   STARTER_APPLE_KEY_ID=<10-char key id>
   STARTER_APPLE_PRIVATE_KEY_PATH=/opt/agentic-app-starter/backend/secrets/AuthKey_<KEYID>.p8   # chmod 600
   # or inline: STARTER_APPLE_PRIVATE_KEY="-----BEGIN PRIVATE KEY-----\n...\n-----END PRIVATE KEY-----\n"
   STARTER_APPLE_REDIRECT_URI=https://<your-domain>/api/auth/oauth/apple/callback
   ```
3. Apple posts the callback as `form_post` (`POST /api/auth/oauth/apple/callback`), which the backend
   handles separately from the Google GET callback.

### How linking works (and why)

- A provider identity already linked to an account always signs in.
- A new provider identity links to an existing account only when the provider email is verified
  **and** the existing account was itself verified by a provider (`emailVerified` or existing
  `oauth`). Password-only accounts are refused with `account_exists` — sign in with the password
  first. This blocks pre-hijacking (attacker registers `victim@example.com` with a password, victim
  later clicks "Continue with Google" and the attacker keeps access). To merge, sign in with the
  password, then use the same verified email with a provider… note that the guard intentionally
  requires a provider-verified account, so the supported path is: use one method consistently or
  create the account with the provider first and then set a password in Settings.
- Accounts can hold several provider links. New provider accounts start with no password and can set
  one in Settings → Account.

## 5. Atlas Agent Engine (optional)

Everything except the agent works without this. To enable the agent:

```sh
# 1) Create/prepare an Atlas project with Agent Engine + a workspace; note the project id, workspace
#    id and a service-account client id/secret.
# 2) From the agent workspace:
cd agent-engine/agents/app-agent
agentengine agent validate
agentengine secret set LLM_API_KEY --scope workspace
agentengine secret set LLM_BASE_URL --scope workspace    # e.g. https://api.openai.com/v1 or https://openrouter.ai/api/v1
agentengine secret set LLM_MODEL --scope workspace       # e.g. gpt-4o-mini
# 3) Long-term memory (project-scoped): needs VOYAGE_API_KEY and MONGODB_URI as project secrets.
agentengine secret set VOYAGE_API_KEY --project-scope
agentengine memory configure --context <agent-engine-project-id>
agentengine memory apply
agentengine build && agentengine deploy
```

4. Update `agent.yaml` egress: replace `app.example.com` under `network.egress` with your
   `STARTER_DOMAIN`, then rebuild/deploy.
5. Configure the backend:
   ```sh
   STARTER_AGENT_ENGINE_PROJECT_ID=<project-id>
   STARTER_AGENT_ENGINE_WORKSPACE_ID=<workspace-id>
   STARTER_AGENT_ENGINE_CLIENT_ID=<service-account-client-id>
   STARTER_AGENT_ENGINE_CLIENT_SECRET=<service-account-client-secret>
   STARTER_AGENT_ENGINE_BASE_URL=https://agentengine.mongodb.com
   STARTER_AGENT_TOOL_SECRET=<from scripts/generate-secrets.sh>
   STARTER_AGENT_TOOL_ENDPOINT=https://<your-domain>/api/agent/tool
   STARTER_APP_URL=https://<your-domain>
   STARTER_LLM_MODEL=gpt-4o-mini          # display label only
   # STARTER_AGENT_ENGINE_MEMORY=0        # disable long-term memory if the memory service isn't configured
   ```
6. Restart the backend. `/settings` (Agent card), `GET /api/agent/status` and the dashboard agent
   panel should show `LLM · <model>`. Test with `python3 evals/run.py --base-url http://127.0.0.1:8000 --group tools --verbose`
   (or your public URL). If something returns 503, check `backend` logs (`Agent Engine invoke failed`)
   and `agentengine workspace sessions list`.

Notes:
- Leave `agent.yaml` `features.memory: false`: app-bound memory writes cannot target another user
  when invoking as a service account. Long-term memory is handled by FastAPI through the hosted
  Memory SDK with explicit `user_id`/`session_id` scoping.
- `project-config.yaml` sets the memory extraction LLM (`provider: openai`, `model: gpt-4o-mini`,
  `api_key_secret: LLM_API_KEY`). If you use OpenRouter, set the memory extraction `base_url` to
  `https://openrouter.ai/api/v1` and the matching model there too, or keep OpenAI for memory.
- Changing tools: edit `agent_app/tool_schema.py`, mirror in
  `backend/app/services/agent/{prompts,tools}.py`, update `system_message.py`, run the offline tests.

## 6. Web Push reminders (optional)

```sh
cd backend && .venv/bin/python scripts/generate-vapid-keys.py
# prints STARTER_VAPID_PUBLIC_KEY, STARTER_VAPID_PRIVATE_KEY, STARTER_VAPID_SUBJECT
```

Add them to the server env (set `STARTER_VAPID_SUBJECT=mailto:you@example.com`, using a real contact
address in production as required by push services). Without keys, Settings → Notifications shows
the reminder section as unconfigured and while-open notifications still work. The scheduler runs
inside the single backend worker; customize the reminder condition in
`backend/app/services/reminders.py` (`_pending_items` / `reminder_payload`).

## 7. Admin console & analytics token

- `STARTER_ADMIN_EMAILS=you@example.com,teammate@example.com` (comma-separated, case-insensitive).
  The matching account must sign in with a real session; local service tokens never qualify.
- Set `STARTER_ANALYTICS_TOKEN` to enable `GET /api/analytics/summary` and
  `scripts/analytics-report.sh`. The admin console shows the same analytics without the token.

## 8. Troubleshooting

| Symptom | Likely cause / fix |
|---------|--------------------|
| `Refusing to start: STARTER_OAUTH_DEV=1 cannot be combined with STARTER_REQUIRE_AUTH=1` | Unset `STARTER_OAUTH_DEV` in production. |
| OAuth callback ends on `/login?oauth_error=invalid_state` | State expired (10 min), already used, or the redirect URI host differs from `STARTER_APP_URL`. Check both env and provider console. |
| `oauth_error=unavailable` | Provider credentials incomplete on the backend (both Google client id + secret; all four Apple values). |
| `oauth_error=account_exists` | The email belongs to a password account; sign in with the password instead (pre-hijack guard). |
| `oauth_error=redirect_uri_mismatch` (from Google) | `STARTER_GOOGLE_REDIRECT_URI` / `STARTER_APP_URL` must exactly match the authorised redirect URI. |
| Agent endpoints return 503 `Atlas Agent Engine` | `STARTER_AGENT_ENGINE_*` not set on the backend. |
| Agent returns 503 `Agent tool authorization is not configured` | `STARTER_AGENT_TOOL_SECRET` missing on the backend. |
| Tool calls fail with 401/expired | Backend `STARTER_AGENT_TOOL_SECRET` must equal the one used when signing (it is signed by the same backend, so this usually means a restart mid-invocation or a clock issue). |
| Agent tool callbacks time out | `agent.yaml` egress allowlist does not include your domain, or `STARTER_AGENT_TOOL_ENDPOINT` is wrong/unreachable. |
| Agent returns 503 `invalid summary/insight` | The model did not return valid JSON; check the workspace secrets/model and retry. |
| Push reminder section says not configured | `STARTER_VAPID_PUBLIC_KEY`/`STARTER_VAPID_PRIVATE_KEY` missing. |
| Analytics summary returns 503/401 | Set `STARTER_ANALYTICS_TOKEN` and send it as `Authorization: Bearer …` or `X-Analytics-Token`. |
| Frontend dev server 502 | Backend not running on :8000 (or set `STARTER_API`). |
| Frontend build fails after a dependency bump | Remove `frontend/node_modules` and run `npm install` again. |
| Backend tests hang after changing the database | Check `MONGODB_URI` points at a reachable cluster; the app fails fast after 5 seconds. |
| `Refusing to start` on boot | `STARTER_OAUTH_DEV=1` cannot be combined with `STARTER_REQUIRE_AUTH=1`; unset dev OAuth in production. |
| `API contract mismatch at /api/...` | Backend response drifted from `frontend/src/lib/schemas.ts`; update the zod schema. |
| Tests fail after changing env names | Tests set `STARTER_*` env vars in `backend/tests/conftest.py`; update the prefix there too. |
