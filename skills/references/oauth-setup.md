# OAuth setup (Google + Apple)

The starter supports email/password plus Google and Apple sign-in. OAuth is optional: without
credentials the buttons show as "not configured" (or are simulated locally with
`PREFIX_OAUTH_DEV=1`). Replace `PREFIX_` with your env prefix and `<domain>` with your host.

## Common values

| Env | Value |
|-----|-------|
| `PREFIX_APP_URL` | `https://<domain>` (public origin; drives redirects, CORS and the default tool endpoint) |
| `PREFIX_GOOGLE_REDIRECT_URI` | `https://<domain>/api/auth/oauth/google/callback` (optional; defaults to request origin + path) |
| `PREFIX_APPLE_REDIRECT_URI` | `https://<domain>/api/auth/oauth/apple/callback` |

Callback routes (backend): `GET /api/auth/oauth/google/callback`,
`GET /api/auth/oauth/apple/callback` and `POST /api/auth/oauth/apple/callback` (Apple
`response_mode=form_post`). Start routes: `GET /api/auth/oauth/{provider}/start`. The callback
redirects to `<frontend>/login#oauth_token=<token>` on success, or `/login?oauth_error=<code>`.

## Google

1. <https://console.cloud.google.com> → create/select a project.
2. **APIs & Services → OAuth consent screen** (Google Auth Platform → Branding/Audience):
   - App name, user support email, developer contact.
   - Authorised domains: `<domain>` (and `localhost` only for local real-credential testing).
   - Scopes: `openid`, `email`, `profile`; add `https://www.googleapis.com/auth/calendar.readonly`
     only if you keep the Google Calendar integration.
   - Audience: External + Testing (add test users) until you publish.
3. **Clients → Create client → Web application**:
   - Authorised JavaScript origins: `https://<domain>` (optional for this server-side flow).
   - Authorised redirect URIs: `https://<domain>/api/auth/oauth/google/callback`.
4. Env:
   ```sh
   PREFIX_GOOGLE_CLIENT_ID=<id>.apps.googleusercontent.com
   PREFIX_GOOGLE_CLIENT_SECRET=<secret>
   PREFIX_GOOGLE_REDIRECT_URI=https://<domain>/api/auth/oauth/google/callback
   ```
5. Calendar (optional): enable **Google Calendar API** in the same project. Settings → Google
   Calendar → Connect uses the same client with scope `calendar.readonly`; if the API is disabled
   the UI links to the enable page and a later Sync works without reconnecting.

## Apple

1. <https://developer.apple.com/account> → Certificates, Identifiers & Profiles.
2. **Identifiers**: create an App ID if needed; create a **Services ID** (e.g.
   `com.example.acme.web`) → configure **Sign in with Apple**:
   - Domains: `<domain>`; Return URLs: `https://<domain>/api/auth/oauth/apple/callback`.
3. **Keys**: create a key with Sign in with Apple enabled; download `AuthKey_<KEYID>.p8` once.
   Note the Key ID and your Team ID.
4. Put the `.p8` on the server at `/opt/<slug>/backend/secrets/AuthKey_<KEYID>.p8` (`chmod 600`,
   directory owned by the deploy user/container-readable), or pass the key inline with literal `\n`.
5. Env:
   ```sh
   PREFIX_APPLE_CLIENT_ID=com.example.acme.web      # Services ID
   PREFIX_APPLE_TEAM_ID=ABCDE12345
   PREFIX_APPLE_KEY_ID=XYZ9876543
   PREFIX_APPLE_PRIVATE_KEY_PATH=/opt/<slug>/backend/secrets/AuthKey_XYZ9876543.p8
   # or: PREFIX_APPLE_PRIVATE_KEY="-----BEGIN PRIVATE KEY-----\n...\n-----END PRIVATE KEY-----\n"
   PREFIX_APPLE_REDIRECT_URI=https://<domain>/api/auth/oauth/apple/callback
   ```
6. The backend signs a 5-minute ES256 client secret from the `.p8` key, checks the `nonce` in the
   `id_token`, and verifies signature/issuer/audience against Apple's JWKS.

## Local development without credentials

```sh
PREFIX_OAUTH_DEV=1 .venv/bin/python -m uvicorn app.main:app --reload --port 8000
```

- `/api/auth/providers` reports `dev: true` for unconfigured providers; the login buttons open an
  in-app consent page (`/api/auth/oauth/{provider}/dev?state=…`) where you choose any email.
- The state is single-use and expires after 10 minutes; submitting creates/links the account and
  redirects with `#oauth_token=…`.
- The backend **refuses to start** if `PREFIX_OAUTH_DEV=1` and `PREFIX_REQUIRE_AUTH=1` are both set.
  Never enable dev mode in production.

## Account linking rules (do not weaken)

- Already-linked provider subject → signs in even if the provider no longer shares an email.
- No email / unverified email from the provider → `no_email` / `unverified`.
- Existing account with the same verified email:
  - created by a provider (has `emailVerified` or existing `oauth`) → the new provider is linked;
  - password-only account (no `emailVerified`, no `oauth`) → refused with `account_exists`. This is
    the pre-hijack guard: password accounts are not email-verified, so auto-linking would let
    someone who pre-registered the address with a password keep access.
- New accounts are created with `emailVerified: true`, no password, and a tenant `settings` row.

## Verifying

```sh
# 1) Providers status
curl -s https://<domain>/api/auth/providers | python3 -m json.tool
# 2) Dev mode end-to-end: open /login, click Continue with Google, submit the dev form → dashboard
# 3) Real providers: sign in once with Google and once with Apple using different emails
# 4) Automated: backend tests (tests/test_oauth.py) + e2e dev-OAuth check in e2e/smoke.mjs
cd backend && .venv/bin/python -m pytest -q tests/test_oauth.py
```

## Troubleshooting

| Error code / symptom | Cause |
|----------------------|-------|
| `unavailable` | Missing/incomplete credentials: Google needs id + secret; Apple needs client id, team id, key id + private key. |
| `invalid_state` / `expired` | State reused, expired (10 min), or provider mismatch; or callback host differs from the one that started the flow (set `PREFIX_APP_URL`). |
| Google page shows `redirect_uri_mismatch` | `PREFIX_GOOGLE_REDIRECT_URI` must exactly match an authorised redirect URI (scheme, host, path). |
| `account_exists` | Email belongs to a password account; sign in with the email + password instead. |
| Apple `invalid_client` | Wrong Services ID / Team ID / Key ID, expired or mismatched `.p8`, or return URL not registered. |
| Apple posts and nothing happens | The backend route is `POST /api/auth/oauth/apple/callback`; make sure your reverse proxy forwards POST bodies (Caddy does by default). |
| Callback lands on the wrong host | Set `PREFIX_APP_URL=https://<domain>` so redirects go to the public origin. |
| Calendar connect says not configured | `PREFIX_GOOGLE_CLIENT_ID/SECRET` missing (Calendar reuses the Google OAuth client). |
| Tokens cannot be decrypted after rotation | You rotated the Google client secret while `PREFIX_TOKEN_KEY` was unset (derived key changed). Set an explicit `PREFIX_TOKEN_KEY`; users reconnect. |
