"""Social sign-in: Google OAuth 2.0 and Sign in with Apple (OIDC).

Server-side authorization-code flow:
  browser → /api/auth/oauth/{provider}/start → provider consent → callback
  → exchange code → verified profile → find/create/link user → session token
  → redirect to <frontend>/login#oauth_token=<token> (fragment: never logged,
    never sent in Referer or to the server).

Security properties:
- Single-use, 10-minute state bound to the provider (stored in `oauth_states`).
- Apple: ES256 client secret signed with the .p8 key, `nonce` in the id_token
  checked, id_token signature/issuer/audience verified against Apple's JWKS.
- Google: code exchanged server-side with the client secret, profile read from
  Google's userinfo endpoint with our access token.
- Accounts are linked by verified email only; unverified provider emails never
  attach to an existing account. A subject already linked logs straight in.
- Pre-hijack guard: password accounts are not email-verified, so an OAuth sign-in with the
  same email is refused (`account_exists`) instead of auto-linking into an account someone
  could have pre-registered with a password. Only OAuth-created / already-linked accounts
  auto-link by verified email.

Real providers activate when their env credentials are set. For local development
`STARTER_OAUTH_DEV=1` simulates any unconfigured provider with an in-app consent page
(no real provider is contacted). Never enable it in production.
"""

from __future__ import annotations

import hmac
import html
import json
import logging
import os
import secrets
import time
import urllib.parse
from datetime import datetime, timedelta, timezone as tz
from typing import Any

import httpx
import jwt
from pymongo.errors import DuplicateKeyError

from ..config import DEFAULT_TIMEZONE
from ..errors import DomainError, Unauthorized
from ..repository import Repo, new_id, repo as default_repo
from ..tenancy import run_as
from . import auth as auth_service

log = logging.getLogger("starter.oauth")

PROVIDERS = ("google", "apple")
LABELS = {"google": "Google", "apple": "Apple"}
STATE_TTL_SECONDS = 600
HTTP_TIMEOUT = 10.0

GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO = "https://openidconnect.googleapis.com/v1/userinfo"
APPLE_AUTH = "https://appleid.apple.com/auth/authorize"
APPLE_TOKEN = "https://appleid.apple.com/auth/token"
APPLE_KEYS = "https://appleid.apple.com/auth/keys"
APPLE_ISSUER = "https://appleid.apple.com"

DEFAULT_FRONTEND_ORIGINS = ("http://localhost:5173", "http://127.0.0.1:5173")
DEV_DEFAULTS = {
    "google": ("alex.google@example.com", "Alex Rivera"),
    "apple": ("alex.apple@example.com", "Alex Rivera"),
}
APP_NAME = "Starter"


class OAuthError(Unauthorized):
    """Sign-in failure with a stable code the login page can translate."""

    def __init__(self, detail: str, code: str = "failed") -> None:
        super().__init__(detail)
        self.code = code


# ---------------------------------------------------------------- config


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _now() -> datetime:
    return datetime.now(tz.utc)


def _iso(d: datetime | None = None) -> str:
    return (d or _now()).isoformat(timespec="seconds")


def dev_mode_enabled() -> bool:
    return _env("STARTER_OAUTH_DEV").lower() in ("1", "true", "yes", "on")


def google_login_config() -> dict[str, str] | None:
    client_id = _env("STARTER_GOOGLE_CLIENT_ID")
    client_secret = _env("STARTER_GOOGLE_CLIENT_SECRET")
    if not client_id or not client_secret:
        return None
    return {
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": _env("STARTER_GOOGLE_REDIRECT_URI"),
    }


def _apple_private_key() -> str:
    key = _env("STARTER_APPLE_PRIVATE_KEY")
    path = _env("STARTER_APPLE_PRIVATE_KEY_PATH")
    if not key and path:
        try:
            with open(path, encoding="utf-8") as f:
                key = f.read().strip()
        except OSError:
            log.warning("could not read STARTER_APPLE_PRIVATE_KEY_PATH")
            key = ""
    return key.replace("\\n", "\n") if key else ""


def _apple_config() -> dict[str, str] | None:
    client_id = _env("STARTER_APPLE_CLIENT_ID")
    team_id = _env("STARTER_APPLE_TEAM_ID")
    key_id = _env("STARTER_APPLE_KEY_ID")
    private_key = _apple_private_key()
    if not all((client_id, team_id, key_id, private_key)):
        return None
    return {
        "client_id": client_id,
        "team_id": team_id,
        "key_id": key_id,
        "private_key": private_key,
        "redirect_uri": _env("STARTER_APPLE_REDIRECT_URI"),
    }


def _config(provider: str) -> dict[str, str] | None:
    if provider == "google":
        return google_login_config()
    if provider == "apple":
        return _apple_config()
    return None


def provider_status() -> list[dict[str, Any]]:
    """Public description of the sign-in buttons the login page should render."""
    dev = dev_mode_enabled()
    out: list[dict[str, Any]] = []
    for pid in PROVIDERS:
        configured = _config(pid) is not None
        out.append(
            {
                "id": pid,
                "label": LABELS[pid],
                "configured": configured,
                "dev": (not configured) and dev,
                "enabled": configured or dev,
            }
        )
    return out


# ---------------------------------------------------------------- URLs / state


def resolve_frontend_origin(request_origin: str = "") -> str:
    """Origin to send the browser back to. Env wins; otherwise the request's own origin."""
    app_url = _env("STARTER_APP_URL")
    if app_url:
        return _origin_of(app_url.split(",")[0])
    origin = _origin_of(request_origin) if request_origin else ""
    # Local backend hit directly (not through the frontend proxy): send the browser to the dev frontend.
    if origin in ("http://127.0.0.1:8000", "http://localhost:8000"):
        return "http://localhost:5173"
    return origin or DEFAULT_FRONTEND_ORIGINS[0]


def _origin_of(url: str) -> str:
    p = urllib.parse.urlsplit(url.strip())
    if p.scheme and p.netloc:
        return f"{p.scheme}://{p.netloc}"
    return url.strip().rstrip("/")


def _redirect_uri(provider: str, cfg: dict[str, str] | None, request_base: str) -> str:
    if cfg and cfg.get("redirect_uri"):
        return cfg["redirect_uri"]
    return request_base.rstrip("/") + f"/api/auth/oauth/{provider}/callback"


def _state_row(state: str, repo: Repo = default_repo) -> dict[str, Any] | None:
    if not state:
        return None
    return next((r for r in repo.list_global("oauth_states") if r.get("state") == state), None)


def origin_for_state(state: str, repo: Repo = default_repo) -> str | None:
    row = _state_row(state, repo=repo)
    return row.get("frontendOrigin") if row else None


def _create_state(
    provider: str,
    redirect_uri: str,
    frontend_origin: str,
    *,
    nonce: str = "",
    dev: bool = False,
    intent: str = "login",
    user_id: str = "",
    repo: Repo = default_repo,
) -> str:
    now = _now()
    for old in repo.list_global("oauth_states"):
        if old.get("expiresAt", "") <= _iso(now):
            repo.delete("oauth_states", old["id"])
    state = secrets.token_urlsafe(32)
    repo.insert(
        "oauth_states",
        {
            "id": new_id(),
            "state": state,
            "provider": provider,
            "redirectUri": redirect_uri,
            "frontendOrigin": frontend_origin,
            "nonce": nonce,
            "dev": dev,
            "intent": intent,
            "userId": user_id,
            "createdAt": _iso(now),
            "expiresAt": _iso(now + timedelta(seconds=STATE_TTL_SECONDS)),
        },
    )
    return state


def _consume_state(state: str, provider: str, repo: Repo = default_repo) -> dict[str, Any]:
    """Validate + delete a state (single use). Raises OAuthError with a UI code."""
    row = _state_row(state, repo=repo)
    if not row or row.get("provider") != provider:
        raise OAuthError("That sign-in link is invalid — please try again", "invalid_state")
    repo.delete("oauth_states", row["id"])
    if row.get("expiresAt", "") <= _iso():
        raise OAuthError("That sign-in link expired — please try again", "expired")
    return row


def error_redirect(origin: str, code: str) -> str:
    return f"{origin.rstrip('/')}/login?oauth_error={urllib.parse.quote(code)}"


def _success_redirect(origin: str, token: str) -> str:
    return f"{origin.rstrip('/')}/login#oauth_token={urllib.parse.quote(token, safe='')}"


def error_redirect_for(state: str, fallback_origin: str, code: str, repo: Repo = default_repo) -> str:
    return error_redirect(origin_for_state(state, repo=repo) or fallback_origin, code)


def cancel(provider: str, state: str, fallback_origin: str, repo: Repo = default_repo) -> str:
    """User cancelled at the provider (or the dev consent page)."""
    row = _state_row(state, repo=repo)
    origin = (row.get("frontendOrigin") if row else None) or fallback_origin
    try:
        _consume_state(state, provider, repo=repo)
    except OAuthError:
        pass
    return error_redirect(origin, "cancelled")


# scaffold:calendar:start
# ---------------------------------------------------------------- Google Calendar connect


CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.readonly"


def state_intent(state: str, repo: Repo = default_repo) -> str:
    row = _state_row(state, repo=repo)
    return str((row or {}).get("intent") or "login")


def start_calendar_url(request_base: str, user_id: str, repo: Repo = default_repo) -> str:
    """Build the Google consent URL for read-only Calendar access (separate from sign-in)."""
    cfg = google_login_config()
    if not cfg:
        raise OAuthError("Google Calendar isn't configured on this server", "unavailable")
    if not user_id or user_id == "local":
        raise OAuthError("Sign in to connect Google Calendar", "unauthorized")
    redirect_uri = _redirect_uri("google", cfg, request_base)
    frontend_origin = resolve_frontend_origin(_origin_of(request_base))
    state = _create_state("google", redirect_uri, frontend_origin, intent="calendar", user_id=user_id, repo=repo)
    params = {
        "client_id": cfg["client_id"],
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": CALENDAR_SCOPE,
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state,
    }
    return GOOGLE_AUTH + "?" + urllib.parse.urlencode(params)


def calendar_success_redirect(origin: str) -> str:
    return f"{origin.rstrip('/')}/settings?calendar=connected"


def calendar_error_redirect(origin: str, code: str) -> str:
    return f"{origin.rstrip('/')}/settings?calendar_error={urllib.parse.quote(code)}"


def cancel_calendar(state: str, fallback_origin: str, repo: Repo = default_repo) -> str:
    row = _state_row(state, repo=repo)
    origin = (row.get("frontendOrigin") if row else None) or fallback_origin
    try:
        _consume_state(state, "google", repo=repo)
    except OAuthError:
        pass
    return calendar_error_redirect(origin, "cancelled")


def handle_calendar_callback(code: str, state: str, repo: Repo = default_repo) -> str:
    """Finish the Calendar OAuth flow for the user stored in the state."""
    st = _state_row(state, repo=repo)
    if not st or st.get("intent") != "calendar" or st.get("provider") != "google":
        raise OAuthError("That calendar connection link is invalid — please try again", "invalid_state")
    origin = st.get("frontendOrigin") or DEFAULT_FRONTEND_ORIGINS[0]
    st = _consume_state(state, "google", repo=repo)
    if st.get("dev"):
        raise OAuthError("That calendar connection link is invalid — please try again", "invalid_state")
    cfg = google_login_config()
    if not cfg:
        raise OAuthError("Google Calendar isn't configured on this server", "unavailable")
    user_id = str(st.get("userId") or "")
    if not user_id:
        raise OAuthError("That calendar connection link is invalid — please try again", "invalid_state")
    if not code:
        raise OAuthError("Google Calendar connection was cancelled", "cancelled")
    tokens = _post_form(
        GOOGLE_TOKEN,
        {
            "code": code,
            "client_id": cfg["client_id"],
            "client_secret": cfg["client_secret"],
            "redirect_uri": st["redirectUri"],
            "grant_type": "authorization_code",
        },
    )
    try:
        from . import google_calendar

        google_calendar.store_tokens(user_id, tokens, repo=repo)
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, OAuthError):
            raise
        log.warning("calendar connect failed: %s", exc)
        raise OAuthError("We couldn't connect Google Calendar — please try again", "calendar_failed") from None
    return calendar_success_redirect(origin)
# scaffold:calendar:end


# ---------------------------------------------------------------- provider URLs


def start_url(provider: str, request_base: str, repo: Repo = default_repo) -> str:
    """Build the provider authorization URL (or the dev consent URL) and store state."""
    if provider not in PROVIDERS:
        raise OAuthError("Unknown sign-in provider", "unknown_provider")
    cfg = _config(provider)
    if not cfg and not dev_mode_enabled():
        raise OAuthError(f"{LABELS[provider]} sign-in isn't configured on this server", "unavailable")

    request_origin = _origin_of(request_base)
    frontend_origin = resolve_frontend_origin(request_origin)
    redirect_uri = _redirect_uri(provider, cfg, request_base)

    if not cfg:
        # Dev mode: simulated consent page hosted by this backend.
        state = _create_state(provider, redirect_uri, frontend_origin, dev=True, repo=repo)
        return f"/api/auth/oauth/{provider}/dev?state={urllib.parse.quote(state, safe='')}"

    if provider == "google":
        state = _create_state(provider, redirect_uri, frontend_origin, repo=repo)
        params = {
            "client_id": cfg["client_id"],
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "prompt": "select_account",
        }
        return GOOGLE_AUTH + "?" + urllib.parse.urlencode(params)

    # Apple: nonce is echoed inside the id_token and checked on callback.
    nonce = secrets.token_urlsafe(16)
    state = _create_state(provider, redirect_uri, frontend_origin, nonce=nonce, repo=repo)
    params = {
        "client_id": cfg["client_id"],
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "name email",
        "response_mode": "form_post",
        "state": state,
        "nonce": nonce,
    }
    return APPLE_AUTH + "?" + urllib.parse.urlencode(params)


# ---------------------------------------------------------------- HTTP helpers


def _post_form(url: str, data: dict[str, str]) -> dict[str, Any]:
    r = httpx.post(url, data=data, headers={"Accept": "application/json"}, timeout=HTTP_TIMEOUT)
    if r.status_code >= 400:
        log.warning("oauth token endpoint %s returned %s: %s", url, r.status_code, r.text[:300])
        raise OAuthError("The sign-in provider rejected the request — please try again", "failed")
    return r.json()


def _get_json(url: str, headers: dict[str, str] | None = None) -> dict[str, Any]:
    r = httpx.get(url, headers=headers or {}, timeout=HTTP_TIMEOUT)
    if r.status_code >= 400:
        log.warning("oauth endpoint %s returned %s: %s", url, r.status_code, r.text[:300])
        raise OAuthError("The sign-in provider rejected the request — please try again", "failed")
    return r.json()


# ---------------------------------------------------------------- providers


def _apple_client_secret(cfg: dict[str, str]) -> str:
    now = int(time.time())
    payload = {
        "iss": cfg["team_id"],
        "iat": now,
        "exp": now + 300,
        "aud": APPLE_ISSUER,
        "sub": cfg["client_id"],
    }
    return jwt.encode(payload, cfg["private_key"], algorithm="ES256", headers={"kid": cfg["key_id"]})


def _verify_apple_id_token(id_token: str, cfg: dict[str, str], nonce: str) -> dict[str, Any]:
    try:
        header = jwt.get_unverified_header(id_token)
        jwks = _get_json(APPLE_KEYS)
        jwk_dict = next((k for k in jwks.get("keys", []) if k.get("kid") == header.get("kid")), None)
        if not jwk_dict:
            raise OAuthError("Apple's signing key wasn't found — please try again", "failed")
        key = jwt.PyJWK.from_dict(jwk_dict).key
        claims = jwt.decode(
            id_token,
            key=key,
            algorithms=["RS256"],
            audience=cfg["client_id"],
            issuer=APPLE_ISSUER,
            options={"require": ["sub", "exp", "iat", "iss", "aud"]},
        )
    except OAuthError:
        raise
    except Exception as exc:  # noqa: BLE001
        log.warning("apple id_token verification failed: %s", exc)
        raise OAuthError("We couldn't verify your Apple sign-in — please try again", "failed") from exc
    if not nonce or not hmac.compare_digest(str(claims.get("nonce", "")), nonce):
        raise OAuthError("We couldn't verify your Apple sign-in — please try again", "invalid_state")
    return claims


def _google_profile(cfg: dict[str, str], code: str, redirect_uri: str) -> dict[str, Any]:
    tokens = _post_form(
        GOOGLE_TOKEN,
        {
            "code": code,
            "client_id": cfg["client_id"],
            "client_secret": cfg["client_secret"],
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        },
    )
    access_token = tokens.get("access_token")
    if not access_token:
        raise OAuthError("Google didn't return an access token — please try again", "failed")
    info = _get_json(GOOGLE_USERINFO, {"Authorization": f"Bearer {access_token}"})
    if not info.get("sub"):
        raise OAuthError("Google didn't return a profile — please try again", "failed")
    return {
        "subject": str(info["sub"]),
        "email": str(info.get("email", "") or ""),
        "verified": _truthy(info.get("email_verified", False)),
        "name": str(info.get("name", "") or ""),
    }


def _apple_user_name(user_json: Any) -> str:
    """Apple only sends the user's name once (first authorization), as a JSON form field."""
    if not user_json:
        return ""
    try:
        data = json.loads(user_json) if isinstance(user_json, str) else user_json
        name = data.get("name") or {}
        return " ".join(x for x in (name.get("firstName"), name.get("lastName")) if x).strip()
    except Exception:  # noqa: BLE001
        return ""


def _apple_profile(cfg: dict[str, str], code: str, redirect_uri: str, nonce: str, user_json: Any = None) -> dict[str, Any]:
    tokens = _post_form(
        APPLE_TOKEN,
        {
            "code": code,
            "client_id": cfg["client_id"],
            "client_secret": _apple_client_secret(cfg),
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        },
    )
    id_token = tokens.get("id_token")
    if not id_token:
        raise OAuthError("Apple didn't return an identity token — please try again", "failed")
    claims = _verify_apple_id_token(id_token, cfg, nonce)
    return {
        "subject": str(claims["sub"]),
        "email": str(claims.get("email", "") or ""),
        # Apple identity tokens assert verified emails; default true when the claim is absent.
        "verified": _truthy(claims.get("email_verified", True)),
        "name": _apple_user_name(user_json),
    }


# ---------------------------------------------------------------- accounts


def login_or_register(
    provider: str,
    subject: str,
    email: str,
    verified: bool,
    name: str = "",
    timezone_name: str = DEFAULT_TIMEZONE,
    repo: Repo = default_repo,
) -> dict[str, Any]:
    """Resolve a provider identity to a user + session (link by verified email only)."""
    if provider not in PROVIDERS or not subject:
        raise OAuthError("Sign-in failed — please try again", "failed")
    email = (email or "").strip().lower()
    label = LABELS[provider]
    users = repo.list_global("users")

    # 1) Already linked → sign in, even if the provider no longer shares an email.
    linked = next((u for u in users if ((u.get("oauth") or {}).get(provider) or {}).get("sub") == subject), None)
    if linked:
        return {"token": auth_service.create_session(linked["id"], repo=repo), "user": auth_service.public_user(linked)}

    if not email or not auth_service.EMAIL_RE.match(email):
        raise OAuthError(
            f"{label} didn't share an email address, so we can't match an account. Use email sign-in or another {label} account.",
            "no_email",
        )
    if not verified:
        raise OAuthError(f"Your {label} email isn't verified. Verify it with {label}, then try again.", "unverified")

    link = {"sub": subject, "email": email, "linkedAt": _iso()}

    # 2) Existing account with the same verified email.
    #    Auto-link only into accounts whose email was verified by a provider (OAuth-created or
    #    already linked). Password accounts are NOT email-verified: auto-linking into one would
    #    let an attacker pre-register victim@example.com with a password and keep access after
    #    the victim signs in with Google/Apple (account pre-hijacking).
    existing = next((u for u in users if u.get("email") == email), None)
    if existing:
        if not (existing.get("emailVerified") or existing.get("oauth")):
            raise OAuthError(
                "An account with this email already exists. Sign in with your email and password instead.",
                "account_exists",
            )
        oauth = dict(existing.get("oauth") or {})
        oauth[provider] = link
        updated = repo.update("users", existing["id"], {"oauth": oauth, "updatedAt": _iso()}) or {**existing, "oauth": oauth}
        return {"token": auth_service.create_session(existing["id"], repo=repo), "user": auth_service.public_user(updated)}

    # 3) Brand-new account: private workspace, no password.
    if not auth_service.registration_open(repo=repo):
        raise OAuthError("Registration is closed on this server.", "registration_closed")
    display = (name or "").strip()[:80] or email.split("@")[0].replace(".", " ").replace("_", " ").title()[:80]
    try:
        user = repo.insert(
            "users",
            {
                "id": new_id(),
                "email": email,
                "name": display,
                "oauth": {provider: link},
                "emailVerified": True,  # verified by the provider at sign-up; safe to link other providers by email
                "createdAt": _iso(),
            },
        )
    except DuplicateKeyError:
        raise OAuthError("An account with this email already exists. Sign in with your email and password instead.", "account_exists") from None
    try:
        tz_name = auth_service.normalize_timezone(timezone_name)
    except DomainError:
        tz_name = DEFAULT_TIMEZONE
    with run_as(user["id"]):
        repo.insert("settings", auth_service.default_settings(display, tz_name))
    return {"token": auth_service.create_session(user["id"], repo=repo), "user": auth_service.public_user(user)}


# ---------------------------------------------------------------- callbacks


def handle_callback(provider: str, code: str, state: str, user_json: Any = None, repo: Repo = default_repo) -> str:
    """Validate state, exchange the code, resolve the account. Returns the frontend redirect URL."""
    if provider not in PROVIDERS:
        raise OAuthError("Unknown sign-in provider", "unknown_provider")
    st = _consume_state(state, provider, repo=repo)
    if st.get("dev"):
        raise OAuthError("That sign-in link is invalid — please try again", "invalid_state")
    cfg = _config(provider)
    if not cfg:
        raise OAuthError(f"{LABELS[provider]} sign-in isn't configured on this server", "unavailable")
    if not code:
        raise OAuthError("Sign-in was cancelled", "cancelled")

    try:
        if provider == "google":
            profile = _google_profile(cfg, code, st["redirectUri"])
        else:
            profile = _apple_profile(cfg, code, st["redirectUri"], st.get("nonce", ""), user_json)
    except OAuthError:
        raise
    except Exception:  # noqa: BLE001
        log.exception("oauth callback failed for %s", provider)
        raise OAuthError("Sign-in failed — please try again", "failed") from None

    result = login_or_register(
        provider,
        profile["subject"],
        profile["email"],
        profile["verified"],
        profile["name"],
        repo=repo,
    )
    return _success_redirect(st["frontendOrigin"], result["token"])


# ---------------------------------------------------------------- dev mode


def peek_dev_state(provider: str, state: str, repo: Repo = default_repo) -> dict[str, Any]:
    if provider not in PROVIDERS:
        raise OAuthError("Unknown sign-in provider", "unknown_provider")
    row = _state_row(state, repo=repo)
    if not row or row.get("provider") != provider or not row.get("dev"):
        raise OAuthError("That sign-in link is invalid — please try again", "invalid_state")
    if row.get("expiresAt", "") <= _iso():
        repo.delete("oauth_states", row["id"])
        raise OAuthError("That sign-in link expired — please try again", "expired")
    if not dev_mode_enabled() or _config(provider):
        raise OAuthError("Dev sign-in is not enabled", "unavailable")
    return row


def dev_complete(provider: str, state: str, email: str, name: str = "", timezone_name: str = "", repo: Repo = default_repo) -> str:
    """Finish a simulated provider consent: create/link the user and redirect with a token."""
    st = peek_dev_state(provider, state, repo=repo)
    st = _consume_state(state, provider, repo=repo)
    email = (email or "").strip().lower()
    if not email or not auth_service.EMAIL_RE.match(email):
        raise OAuthError("Enter a valid email address", "invalid_email")
    result = login_or_register(
        provider,
        subject=f"dev|{provider}|{email}",
        email=email,
        verified=True,
        name=name or "",
        timezone_name=timezone_name.strip() or DEFAULT_TIMEZONE,
        repo=repo,
    )
    return _success_redirect(st["frontendOrigin"], result["token"])


def dev_consent_html(provider: str, state: str) -> str:
    label = LABELS.get(provider, provider)
    default_email, default_name = DEV_DEFAULTS.get(provider, ("alex@example.com", "Alex Rivera"))
    logo = _PROVIDER_LOGOS.get(provider, "")
    action = f"/api/auth/oauth/{provider}/dev"
    cancel = f"/api/auth/oauth/{provider}/dev/cancel?state={urllib.parse.quote(state, safe='')}"
    s = html.escape(state, quote=True)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<meta name="robots" content="noindex" />
<title>{APP_NAME} · Continue with {html.escape(label)}</title>
<style>
  :root {{ color-scheme: dark; }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; min-height: 100vh; display: grid; place-items: center; padding: 24px;
    color: #e9edfa; font-family: Inter, ui-sans-serif, system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif;
    background: radial-gradient(1000px 600px at 15% -10%, rgba(99,102,241,.28), transparent 60%),
                radial-gradient(900px 520px at 90% -5%, rgba(217,70,239,.16), transparent 58%),
                radial-gradient(900px 560px at 50% 115%, rgba(20,184,166,.11), transparent 60%), #060913; }}
  .card {{ width: 100%; max-width: 430px; padding: 30px 28px 26px; border-radius: 24px;
    background: linear-gradient(180deg, rgba(255,255,255,.06), rgba(255,255,255,.025));
    border: 1px solid rgba(255,255,255,.09); box-shadow: 0 1px 0 rgba(255,255,255,.05) inset, 0 30px 70px -34px rgba(0,0,0,.8);
    backdrop-filter: blur(18px); }}
  .brand {{ display: flex; align-items: center; gap: 9px; font-size: 14px; font-weight: 800; letter-spacing: -.01em; margin-bottom: 22px; }}
  .brand i {{ width: 22px; height: 22px; border-radius: 7px; display: inline-block;
    background: linear-gradient(135deg, #818cf8, #c084fc 55%, #f0abfc); opacity: .9; }}
  .eyebrow {{ text-transform: uppercase; letter-spacing: .14em; font-size: 10.5px; font-weight: 800; color: #fbbf24; }}
  h1 {{ margin: 8px 0 0; font-size: 25px; line-height: 1.15; letter-spacing: -.02em; font-weight: 850;
    background: linear-gradient(100deg, #fff, #c7d2fe 45%, #f0abfc); -webkit-background-clip: text; background-clip: text; color: transparent; }}
  p {{ margin: 10px 0 0; font-size: 13px; line-height: 1.55; color: rgba(233,237,250,.6); }}
  .provider {{ display: flex; align-items: center; gap: 11px; margin-top: 20px; padding: 12px 14px; border-radius: 14px;
    border: 1px solid rgba(255,255,255,.09); background: rgba(255,255,255,.035); }}
  .provider svg {{ width: 22px; height: 22px; flex: none; }}
  .provider b {{ font-size: 13.5px; color: #fff; }}
  .provider span {{ display: block; font-size: 11.5px; color: rgba(233,237,250,.5); margin-top: 1px; }}
  label {{ display: block; margin-top: 15px; font-size: 12px; font-weight: 700; color: rgba(233,237,250,.72); }}
  input {{ width: 100%; margin-top: 6px; padding: 11px 12px; border-radius: 11px; border: 1px solid rgba(255,255,255,.1);
    background: rgba(255,255,255,.04); color: #fff; font: inherit; font-size: 13.5px; outline: none; }}
  input:focus {{ border-color: rgba(129,140,248,.7); box-shadow: 0 0 0 3px rgba(99,102,241,.2); }}
  .row {{ display: flex; align-items: center; gap: 10px; margin-top: 20px; }}
  button {{ flex: 1; display: inline-flex; align-items: center; justify-content: center; gap: 6px; cursor: pointer;
    padding: 11px 14px; border-radius: 11px; border: 0; font: inherit; font-size: 13.5px; font-weight: 700; color: #fff;
    background: linear-gradient(135deg, #6366f1 0%, #8b5cf6 55%, #d946ef 120%);
    box-shadow: 0 10px 26px -10px rgba(124,58,237,.7), 0 1px 0 rgba(255,255,255,.25) inset; }}
  button:hover {{ filter: brightness(1.08); }}
  a.cancel {{ font-size: 12.5px; font-weight: 650; color: rgba(233,237,250,.55); text-decoration: none; padding: 10px 8px; }}
  a.cancel:hover {{ color: #fff; }}
  .note {{ margin-top: 16px; padding-top: 14px; border-top: 1px solid rgba(255,255,255,.07); font-size: 11.5px; line-height: 1.55; color: rgba(233,237,250,.42); }}
</style>
</head>
<body>
  <main class="card">
    <div class="brand"><i></i>{APP_NAME}</div>
    <div class="eyebrow">Dev OAuth mode</div>
    <h1>Continue with {html.escape(label)}</h1>
    <p>This server has no {html.escape(label)} credentials configured, so this local consent screen simulates the provider. No data leaves your machine.</p>

    <div class="provider" style="border-color: rgba(255,255,255,.1)">
      {logo}
      <div><b>{html.escape(label)}</b><span>Simulated identity provider · dev only</span></div>
    </div>

    <form method="post" action="{html.escape(action, quote=True)}">
      <input type="hidden" name="state" value="{s}" />
      <input type="hidden" name="timezone" id="tz" value="UTC" />
      <label for="dev-name">Name</label>
      <input id="dev-name" name="name" value="{html.escape(default_name, quote=True)}" maxlength="80" autocomplete="name" />
      <label for="dev-email">Email</label>
      <input id="dev-email" name="email" type="email" required value="{html.escape(default_email, quote=True)}" autocomplete="email" />
      <div class="row">
        <button type="submit">Continue with {html.escape(label)} →</button>
        <a class="cancel" href="{html.escape(cancel, quote=True)}">Cancel</a>
      </div>
    </form>

    <p class="note">Use any email above to simulate a different {html.escape(label)} account. An existing OAuth-verified {APP_NAME} account with the same verified email gets {html.escape(label)} linked to it. This screen only exists because <code>STARTER_OAUTH_DEV=1</code> is set on the backend.</p>
  </main>
  <script>
    try {{ document.getElementById('tz').value = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC' }} catch (e) {{}}
  </script>
</body>
</html>"""


def dev_error_html(detail: str, code: str, login_href: str = "/login") -> str:
    safe = html.escape(detail)
    href = html.escape(login_href, quote=True)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8" /><meta name="viewport" content="width=device-width, initial-scale=1" />
<meta name="robots" content="noindex" /><title>{APP_NAME} · Sign-in link expired</title>
<style>
  body {{ margin:0; min-height:100vh; display:grid; place-items:center; padding:24px; color:#e9edfa; font-family:Inter,system-ui,sans-serif;
    background: radial-gradient(900px 560px at 50% -10%, rgba(99,102,241,.25), transparent 60%), #060913; }}
  .card {{ max-width:400px; padding:28px; border-radius:22px; border:1px solid rgba(255,255,255,.09); background:rgba(255,255,255,.04); }}
  h1 {{ margin:0 0 8px; font-size:22px; letter-spacing:-.02em; }}
  p {{ margin:0 0 18px; font-size:13px; line-height:1.55; color:rgba(233,237,250,.6); }}
  a {{ display:inline-block; padding:10px 16px; border-radius:10px; text-decoration:none; color:#fff; font-size:13px; font-weight:700;
    background:linear-gradient(135deg,#6366f1,#8b5cf6 55%,#d946ef); }}
</style></head>
<body><main class="card"><h1>Sign-in link expired</h1><p>{safe} ({html.escape(code)})</p><a href="{href}">Back to sign in</a></main></body></html>"""


_PROVIDER_LOGOS = {
    "google": """<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="#4285F4" d="M23.5 12.27c0-.85-.08-1.67-.22-2.45H12v4.64h6.45a5.52 5.52 0 0 1-2.39 3.62v3h3.86c2.26-2.08 3.58-5.15 3.58-8.81z"/><path fill="#34A853" d="M12 24c3.24 0 5.96-1.07 7.95-2.91l-3.86-3c-1.07.72-2.44 1.15-4.09 1.15-3.14 0-5.8-2.12-6.75-4.97H1.26v3.1A12 12 0 0 0 12 24z"/><path fill="#FBBC05" d="M5.25 14.27a7.2 7.2 0 0 1 0-4.54v-3.1H1.26a12 12 0 0 0 0 10.74l3.99-3.1z"/><path fill="#EA4335" d="M12 4.77c1.77 0 3.35.61 4.6 1.8l3.42-3.42C17.95 1.19 15.24 0 12 0A12 12 0 0 0 1.26 6.63l3.99 3.1C6.2 6.88 8.86 4.77 12 4.77z"/></svg>""",
    "apple": """<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="#fff" d="M16.37 12.78c.03 3.2 2.81 4.27 2.84 4.28-.02.08-.44 1.52-1.46 3-.88 1.29-1.79 2.57-3.23 2.6-1.41.03-1.87-.84-3.48-.84-1.62 0-2.12.81-3.46.87-1.39.05-2.45-1.39-3.33-2.67C2.44 17.1.99 12.6 2.84 9.58a5.16 5.16 0 0 1 4.35-2.64c1.36-.03 2.65.92 3.48.92.83 0 2.39-1.13 4.03-.97.69.03 2.61.28 3.85 2.1-.1.06-2.3 1.34-2.27 3.99l.09-.2zM13.6 4.98c.74-.89 1.23-2.13 1.1-3.37-1.06.04-2.35.71-3.11 1.6-.68.79-1.28 2.05-1.12 3.26 1.18.09 2.39-.6 3.13-1.49z"/></svg>""",
}


class OAuthUseCases:
    """Injectable OAuth use cases (repository passed in by FastAPI DI)."""

    def __init__(self, repo: Repo) -> None:
        self.repo = repo

    def providers(self) -> dict[str, Any]:
        return {"providers": provider_status(), "devMode": dev_mode_enabled()}

    resolve_frontend_origin = staticmethod(resolve_frontend_origin)
    error_redirect = staticmethod(error_redirect)
    dev_consent_html = staticmethod(dev_consent_html)
    dev_error_html = staticmethod(dev_error_html)

    def origin_for_state(self, state: str) -> str | None:
        return origin_for_state(state, repo=self.repo)

    def start_url(self, provider: str, request_base: str) -> str:
        return start_url(provider, request_base, repo=self.repo)

    # scaffold:calendar:start
    def state_intent(self, state: str) -> str:
        return state_intent(state, repo=self.repo)

    def start_calendar_url(self, request_base: str, user_id: str) -> str:
        return start_calendar_url(request_base, user_id, repo=self.repo)

    def handle_calendar_callback(self, code: str, state: str) -> str:
        return handle_calendar_callback(code, state, repo=self.repo)

    def cancel_calendar(self, state: str, fallback_origin: str) -> str:
        return cancel_calendar(state, fallback_origin, repo=self.repo)

    calendar_error_redirect = staticmethod(calendar_error_redirect)
    # scaffold:calendar:end

    def cancel(self, provider: str, state: str, fallback_origin: str) -> str:
        return cancel(provider, state, fallback_origin, repo=self.repo)

    def handle_callback(self, provider: str, code: str, state: str, user_json: Any = None) -> str:
        return handle_callback(provider, code, state, user_json, repo=self.repo)

    def peek_dev_state(self, provider: str, state: str) -> dict[str, Any]:
        return peek_dev_state(provider, state, repo=self.repo)

    def dev_complete(self, provider: str, state: str, email: str, name: str = "", timezone_name: str = "") -> str:
        return dev_complete(provider, state, email, name, timezone_name, repo=self.repo)
