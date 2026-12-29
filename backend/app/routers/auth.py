"""Email/password authentication routes (+ optional OAuth sign-in)."""

from __future__ import annotations

import logging
import urllib.parse  # scaffold:oauth

from fastapi import APIRouter, Body, Depends, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse  # scaffold:oauth
from pydantic import BaseModel

from ..admin_access import is_admin_email  # scaffold:admin
from ..config import DEFAULT_TIMEZONE
from ..dependencies import AuthUseCasesDep, OptionalPrincipalDep, PrincipalDep, SessionDep, require_principal
from ..dependencies import OAuthUseCasesDep  # scaffold:oauth
from ..errors import ValidationError
from ..models import OkResponse
from ..services import auth as auth_service
from ..services.oauth import OAuthError  # scaffold:oauth

log = logging.getLogger("starter.auth")

router = APIRouter(prefix="/api/auth", tags=["auth"])


class RegisterIn(BaseModel):
    email: str
    password: str
    name: str = ""
    timezone: str = DEFAULT_TIMEZONE


class LoginIn(BaseModel):
    email: str
    password: str


class PasswordIn(BaseModel):
    password: str = ""


class ChangePasswordIn(BaseModel):
    currentPassword: str = ""
    newPassword: str


def _token_from(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:]
    api_key = request.headers.get("x-api-key", "")
    if api_key:
        return api_key
    return request.cookies.get(auth_service.session_cookie_name(), "")


# scaffold:oauth:start
def _base(request: Request) -> str:
    return str(request.base_url).rstrip("/")


async def _form(request: Request) -> dict[str, str]:
    """Parse an application/x-www-form-urlencoded body (Apple form_post, dev consent)."""
    raw = (await request.body()).decode("utf-8", errors="replace")
    parsed = urllib.parse.parse_qs(raw, keep_blank_values=True)
    return {k: v[0] for k, v in parsed.items() if v}
# scaffold:oauth:end


# ---------------------------------------------------------------- email + password


@router.post("/register", status_code=201)
def register(body: RegisterIn, request: Request, response: Response, auth: AuthUseCasesDep) -> dict:
    result = auth.register(body.email, body.password, body.name, body.timezone)
    auth_service.set_session_cookie(response, request, result["token"])
    return result


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, auth: AuthUseCasesDep) -> dict:
    result = auth.login(body.email, body.password)
    auth_service.set_session_cookie(response, request, result["token"])
    return result


@router.post("/logout", response_model=OkResponse, dependencies=[Depends(require_principal)])
def logout(request: Request, response: Response, auth: AuthUseCasesDep) -> dict:
    auth.logout(_token_from(request))
    auth_service.clear_session_cookie(response, request)
    return {"ok": True}


@router.get("/me")
def me(principal: OptionalPrincipalDep) -> dict:
    return {
        "authenticated": principal.authenticated,
        "mode": principal.mode,
        "required": auth_service.auth_required(),
        "user": principal.user,
        "isAdmin": bool(principal.mode == "session" and principal.user and is_admin_email(principal.user.get("email"))),  # scaffold:admin
    }


@router.post("/change-password")
def change_password(body: ChangePasswordIn, request: Request, response: Response, principal: SessionDep, auth: AuthUseCasesDep) -> dict:
    token = auth.change_password(principal.user_id, body.currentPassword, body.newPassword)
    auth_service.set_session_cookie(response, request, token)
    return {"ok": True, "token": token}


@router.delete("/me", response_model=OkResponse)
def delete_me(request: Request, response: Response, principal: PrincipalDep, auth: AuthUseCasesDep, body: PasswordIn | None = Body(default=None)) -> dict:
    if principal.mode != "session":
        raise ValidationError("Sign in with an account to delete it (the local workspace can't be deleted)")
    auth.delete_account(principal.user_id, body.password if body else "")
    auth_service.clear_session_cookie(response, request)
    return {"ok": True}


# scaffold:oauth:start
# ---------------------------------------------------------------- social sign-in


@router.get("/providers")
def providers(oauth: OAuthUseCasesDep) -> dict:
    """Which social buttons are usable on this server (and whether dev mode simulates them)."""
    return oauth.providers()


@router.get("/oauth/{provider}/start")
def oauth_start(provider: str, request: Request, oauth: OAuthUseCasesDep) -> RedirectResponse:
    base = _base(request)
    fallback = oauth.resolve_frontend_origin(base)
    try:
        target = oauth.start_url(provider, base)
    except OAuthError as e:
        target = oauth.error_redirect(fallback, e.code)
    return RedirectResponse(target, status_code=302)


def _redirect_with_session_cookie(target: str, request: Request, status_code: int = 303) -> RedirectResponse:
    response = RedirectResponse(target, status_code=status_code)
    parsed = urllib.parse.urlsplit(target)
    fragment = urllib.parse.parse_qs(parsed.fragment)
    token = (fragment.get("oauth_token") or [""])[0]
    if token:
        auth_service.set_session_cookie(response, request, token)
    return response


def _finish_oauth(oauth: OAuthUseCasesDep, request: Request, provider: str, code: str, state: str, user_json=None, error: str = "") -> RedirectResponse:
    base = _base(request)
    fallback = oauth.resolve_frontend_origin(base)
    # scaffold:calendar:start
    if provider == "google" and state and oauth.state_intent(state) == "calendar":
        origin = oauth.origin_for_state(state) or fallback
        if error:
            return RedirectResponse(oauth.cancel_calendar(state, fallback), status_code=303)
        try:
            target = oauth.handle_calendar_callback(code, state)
        except OAuthError as e:
            target = oauth.calendar_error_redirect(origin, e.code)
        except Exception:  # noqa: BLE001
            log.exception("unexpected Google Calendar callback failure")
            target = oauth.calendar_error_redirect(origin, "failed")
        return RedirectResponse(target, status_code=303)
    # scaffold:calendar:end
    if error:
        # User denied consent / provider errored before issuing a code.
        return RedirectResponse(oauth.cancel(provider, state, fallback), status_code=303)
    origin = oauth.origin_for_state(state) or fallback
    try:
        target = oauth.handle_callback(provider, code, state, user_json)
    except OAuthError as e:
        target = oauth.error_redirect(origin, e.code)
    except Exception:  # noqa: BLE001
        log.exception("unexpected oauth callback failure for %s", provider)
        target = oauth.error_redirect(origin, "failed")
    return _redirect_with_session_cookie(target, request, 303)


@router.get("/oauth/{provider}/callback")
def oauth_callback(
    provider: str,
    request: Request,
    oauth: OAuthUseCasesDep,
    code: str = "",
    state: str = "",
    error: str = "",
    error_description: str = "",
) -> RedirectResponse:
    if error_description:
        log.info("oauth %s returned error=%s (%s)", provider, error, error_description[:160])
    return _finish_oauth(oauth, request, provider, code, state, None, error)


@router.post("/oauth/apple/callback")
async def oauth_apple_callback(request: Request, oauth: OAuthUseCasesDep) -> RedirectResponse:
    """Apple posts the authorization result back as form data (`response_mode=form_post`)."""
    form = await _form(request)
    return _finish_oauth(oauth, request, "apple", form.get("code", ""), form.get("state", ""), form.get("user"), form.get("error", ""))


# ---- dev-mode simulated provider (only when STARTER_OAUTH_DEV=1 and provider unconfigured) ----


@router.get("/oauth/{provider}/dev", response_class=HTMLResponse)
def oauth_dev_page(provider: str, request: Request, oauth: OAuthUseCasesDep, state: str = "") -> HTMLResponse:
    try:
        oauth.peek_dev_state(provider, state)
    except OAuthError as e:
        origin = oauth.origin_for_state(state) or oauth.resolve_frontend_origin(_base(request))
        return HTMLResponse(oauth.dev_error_html(e.detail, e.code, origin.rstrip("/") + "/login"), status_code=400)
    return HTMLResponse(oauth.dev_consent_html(provider, state))


@router.post("/oauth/{provider}/dev")
async def oauth_dev_complete(provider: str, request: Request, oauth: OAuthUseCasesDep) -> RedirectResponse:
    form = await _form(request)
    state = form.get("state", "")
    origin = oauth.origin_for_state(state) or oauth.resolve_frontend_origin(_base(request))
    try:
        target = oauth.dev_complete(provider, state, form.get("email", ""), form.get("name", ""), form.get("timezone", ""))
    except OAuthError as e:
        target = oauth.error_redirect(origin, e.code)
    return _redirect_with_session_cookie(target, request, 303)


@router.get("/oauth/{provider}/dev/cancel")
def oauth_dev_cancel(provider: str, request: Request, oauth: OAuthUseCasesDep, state: str = "") -> RedirectResponse:
    fallback = oauth.resolve_frontend_origin(_base(request))
    return RedirectResponse(oauth.cancel(provider, state, fallback), status_code=303)
# scaffold:oauth:end
