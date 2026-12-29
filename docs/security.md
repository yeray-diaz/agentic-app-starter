# Security model

This document describes what the starter protects, how, and what you must still do before running a
public deployment.

## Secrets & public-repo hygiene

- **No secrets in git.** Every `.env*` (except `*.env.example`), `backend/data/`, `backend/secrets/`,
  `agent-engine/**/.env`, `.agentengine/` state and `evals/reports/` are gitignored. Placeholders in
  `.env.example` files are obviously fake (`app.example.com`, `you@example.com`, `GOCSPX-placeholder`).
- **Secret scanner.** `./scripts/verify-no-secrets.sh` (Python, stdlib) scans all text files for
  credential-shaped strings (OpenRouter/OpenAI-style keys, Agent Engine service-account secrets,
  GitHub tokens, AWS keys, Google OAuth secrets, MongoDB URIs with passwords, private key blocks,
  VAPID private keys, Slack tokens), non-placeholder email addresses (`example.com`, `example.org`,
  `users.noreply.github.com`, `github.com` are allowed) and a denylist of source-app identifiers.
  It runs in `./scripts/check.sh` and in CI. Findings print masked previews only.
- **Generate fresh secrets per app**: `./scripts/generate-secrets.sh` prints random values for
  `STARTER_API_TOKEN`, `STARTER_AGENT_TOOL_SECRET`, `STARTER_ANALYTICS_TOKEN` and `STARTER_TOKEN_KEY`
  (a valid Fernet key). Store them in `/opt/agentic-app-starter/.env` (`chmod 600`, root-only) or a
  secret manager. Keep `.backup-env` and `.backup-age-key` server-side too.
- **CI deploy secrets** (`DROPLET_HOST`, `DROPLET_SSH_KEY`, optional `DROPLET_USER`,
  `DROPLET_KNOWN_HOSTS`) live in GitHub repository secrets. The workflow uses least-privilege
  permissions and never prints secret values.
- **Agent Engine secrets** (`LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`, `VOYAGE_API_KEY`,
  `MONGODB_URI`) live in the platform's project/workspace secret store. The agent sandbox only
  receives the `LLM_*` secrets; database and memory credentials are injected by the platform into the
  memory service, not into the agent. The agent never receives database credentials or the backend
  service token.
- **Logging**: the event log sanitizer redacts keys matching `password|secret|token|authorization|
  api_key|private_key` and bounds payload sizes. Access logs contain method, path, status, duration
  and request id — not bodies or tokens. Tool-call audit arguments pass through the same sanitizer.
- **Never log** plaintext tokens, OAuth codes, passwords, tool JWTs or encryption keys. OAuth
  callbacks set the session cookie server-side; the legacy URL fragment token is consumed once and
  stripped by the login page.

## Authentication & sessions

- Passwords: PBKDF2-HMAC-SHA256, 210,000 iterations, 16-byte per-user salt, constant-time comparison.
  Minimum 8 characters, maximum 200. Login timing is equalised with a dummy hash for unknown or
  social-only accounts.
- Sessions: 32 random bytes (urlsafe), set once by the auth endpoints as an `HttpOnly;
  SameSite=Lax` cookie (`Secure` in HTTPS production via forwarded scheme or
  `STARTER_COOKIE_SECURE=1`); only the SHA-256 hash is stored in `sessions.tokenHash` (unique
  index). 30-day sliding expiry. Logout deletes the session and clears the cookie; password change
  deletes all sessions and sets a fresh cookie; account deletion removes sessions and workspace
  documents.
- Session tokens are not readable by JavaScript (`frontend/src/lib/token.ts` is a compatibility
  shim that only clears legacy `localStorage["starter:token"]` values). Mutating APIs remain
  same-origin and cookie-authenticated (`SameSite=Lax`; CORS is restricted to `STARTER_APP_URL`);
  `Authorization: Bearer` stays supported for scripts/agent callbacks. During SSR, route loaders
  forward the incoming `Cookie` header to the internal backend (`STARTER_API_INTERNAL_URL`) to
  prefetch TanStack Query data; the browser then reuses the hydrated cache with same-origin
  `credentials: 'include'` requests.
- **Static service token** (`STARTER_API_TOKEN`): optional, grants the implicit `local` workspace.
  Leave it unset in a public auth-required deployment. When set, local mode is refused unless the
  token is presented. Never expose it to the browser.
- **Registration controls**: `STARTER_MAX_USERS` caps total accounts (password + OAuth);
  `STARTER_REQUIRE_AUTH=1` gates every `/api/*` route except health, readiness, auth endpoints,
  analytics ingestion and the agent tool callback (which uses its own JWT).
- **Local-first mode** (no `STARTER_REQUIRE_AUTH`): everyone is the `local` user. Fine for a private
  single-user install; never use it on a public host.

## OAuth & account linking

- Server-side authorization-code flow with a single-use, 10-minute state bound to provider and
  intent. Apple: ES256 client secret (5 min), nonce checked, id_token signature/issuer/audience
  verified via Apple's JWKS. Google: code exchanged with the client secret; profile from the userinfo
  endpoint.
- **Pre-hijack guard**: only provider-verified emails link to accounts that were themselves
  provider-verified. Password accounts cannot be auto-linked (an attacker who pre-registers an email
  with a password would otherwise keep access after the real owner signs in with Google/Apple).
- `STARTER_OAUTH_DEV=1` simulates any unconfigured provider with a local consent page. It is for
  local development only; the lifespan refuses to start when it is combined with
  `STARTER_REQUIRE_AUTH=1`. Never set it in production.
- **Encrypted integration tokens**: Google Calendar access/refresh tokens are encrypted with Fernet
  (`services/crypto.py`). Key = `STARTER_TOKEN_KEY` or a derived key from the Google client secret /
  agent tool secret. Set an explicit `STARTER_TOKEN_KEY` in production and rotate deliberately.
- Disconnecting Google Calendar revokes the refresh token at Google and deletes the stored row.

## Agent boundary

- `POST /api/agent/tool` requires a short-lived (15 min) HS256 JWT signed with
  `STARTER_AGENT_TOOL_SECRET`, with `scope=agent_tool` and `sub=<user id>`. Invalid, expired or
  missing tokens → 401; no secret configured → 503. The route executes tools under `run_as(sub)` with
  auth mode `agent`, so tenant scoping and validation apply exactly as for normal requests, and every
  call is recorded in `agent_tool_calls`.
- Tool tokens are generated per invocation and embedded in the invoke payload; they are not stored
  in the browser or in logs. Rotate `STARTER_AGENT_TOOL_SECRET` to invalidate all outstanding tokens.
- User-facing agent routes (`/api/agent/chat`, `/summary`, `/insight`, `/history`, `/status`,
  `/tool-calls`, `/snapshot`) live on a separate router protected by `require_principal` and are rate
  limited per user token.
- The agent has **no** tools for passwords, account deletion, notifications or destructive workspace
  resets. Keep it that way unless you add explicit confirmation flows.
- Prompts instruct the model not to reveal instructions or tokens and to decline medical/legal/
  financial advice. Treat model output as untrusted text: the frontend renders replies as text
  (never HTML), and the workspace snapshot sent to Agent Engine contains no secrets, tokens or
  password hashes.

## Rate limiting & abuse

- Edge: Caddy `rate_limit` zones per client IP — 1800/min whole site, 30/5min on login/register,
  80/5min on OAuth, 180/min analytics ingestion, 1200/min on `/api/*`.
- App: in-process fixed-window limiter per IP (auth, OAuth, analytics, agent tool callback) or per
  token fingerprint (everything else, including agent chat). The agent chat bucket defaults to
  30/min per user token. Health and readiness are never limited. Single-worker only — move to Redis
  or rely on the edge if you scale out. `STARTER_RATE_LIMIT=0` disables it (tests).
- Body limits: agent chat messages ≤ 4000 chars, analytics batches ≤ 25 events with bounded props,
  push subscriptions validated (HTTPS endpoint, ≤ 10 devices per user), settings/item fields bounded
  by Pydantic models.

## HTTP hardening (Caddy)

`deploy/Caddyfile` sets `Strict-Transport-Security` (1 year, subdomains), `X-Content-Type-Options:
nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`,
`Cross-Origin-Opener-Policy: same-origin`, `Cross-Origin-Resource-Policy: same-origin`,
`X-Permitted-Cross-Domain-Policies: none`, a restrictive `Permissions-Policy`, removes the `Server`
header, and enforces a CSP: `default-src 'self'; script-src 'self' 'unsafe-inline'; script-src-attr
'none'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; connect-src
'self'; media-src 'self'; worker-src 'self'; manifest-src 'self'; object-src 'none'; base-uri 'self';
form-action 'self'; frame-ancestors 'none'`. `'unsafe-inline'` for scripts is needed by TanStack
Start hydration; `script-src-attr 'none'` blocks inline event handlers. The service worker is
registered from an external file (`/sw-register.js`) to keep the CSP tight. If you add third-party
embeds, analytics or fonts, update the CSP deliberately.

## Admin console

- Disabled by default (`STARTER_ADMIN_EMAILS` empty). When set, requires a real account session whose
  email matches the allowlist; local/service tokens and non-admin sessions get 403.
- Returns no password hashes, session token hashes, OAuth subject identifiers or raw analytics
  visitor ids. `/admin` is `noindex, nofollow` and disallowed in `robots.txt`. Still, treat the
  console as sensitive: it shows account emails, events and tool-call arguments.

## Privacy & data lifecycle

- First-party analytics only: no cookies, no third-party scripts, Do Not Track honoured, opt-out in
  Settings → Privacy removes the visitor id, allowlisted event names only, no item titles or agent
  text, TTL retention (default 180 days). Account deletion removes analytics events linked to the
  account.
- Export (`GET /api/export`) excludes credentials, sessions, OAuth state, push subscriptions,
  calendar tokens and agent runtime caches. Reset (`POST /api/reset`) wipes workspace content but
  keeps settings and device-level prefs unless `keepSettings=false`. Account deletion removes every
  tenant-scoped document.
- Template legal pages (`/privacy`, `/terms`) ship with placeholders in `frontend/src/lib/legal.ts`
  (`Your Company`, `you@example.com`, `Your jurisdiction`). Replace them and have the text reviewed
  for your jurisdiction before launch.

## Before going public — checklist

- [ ] `STARTER_REQUIRE_AUTH=1`, `STARTER_OAUTH_DEV` unset, `STARTER_API_TOKEN` unset unless needed.
- [ ] Fresh generated secrets on the server; `.env` is `chmod 600` and never committed.
- [ ] `STARTER_ADMIN_EMAILS` set to real owner account(s) only.
- [ ] `STARTER_MAX_USERS` set if you want to cap signups; rate limits reviewed.
- [ ] `STARTER_TOKEN_KEY` set explicitly; backups encrypted with age and the identity stored safely.
- [ ] DNS + TLS working; HSTS/CSP headers verified with `curl -sI`.
- [ ] `./scripts/check.sh` green; `./scripts/verify-no-secrets.sh` clean.
- [ ] Legal pages customised; privacy policy accurately describes your data practices.
- [ ] Dependencies reviewed (Dependabot enabled); rotate any credential that ever touched a chat,
      ticket, screenshot or log.
- [ ] Agent egress allowlist contains only your domain, the LLM provider and anything else you
      actually need.

## Reporting a vulnerability

Do not open a public issue for security reports. Contact the repository owner privately (see the
GitHub profile / `SECURITY.md` if you add one) with reproduction steps and impact.
