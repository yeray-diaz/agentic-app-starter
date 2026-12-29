"""FastAPI dependencies: request-scoped repository, identity and tenant context.

Routers declare these with `Depends(...)` instead of relying on auth middleware globals:
- `require_principal` resolves the bearer / static service token, enforces the auth gate, and
  binds the tenant context (`userId` + auth mode) for the whole request.
- `optional_principal` does the same without enforcing auth (`GET /api/auth/me`).
- `require_session` narrows to account sessions only.
- `get_repo` / `get_clock` come from `app.state`, so tests and deployments can override them
  through `app.dependency_overrides` or app wiring.
"""

from __future__ import annotations

import hashlib
import hmac
import os
from dataclasses import dataclass
from typing import Annotated, Any, AsyncIterator

from fastapi import Depends, Request

from .admin_access import is_admin_email  # scaffold:admin
from .clock import Clock, clock as default_clock
from .errors import Forbidden, Unauthorized
from .repository import Repo, repo as default_repo, reset_current_repo, set_current_repo
from .services.admin import AdminUseCases  # scaffold:admin
from .services.agent.use_cases import AgentUseCases  # scaffold:agent
from .services.workflows import WorkflowUseCases  # scaffold:agent
from .services.analytics import AnalyticsUseCases  # scaffold:analytics
from .services.auth import AuthUseCases
from .services.event_log import EventLogUseCases
from .services.items import ItemUseCases
from .services.maintenance import MaintenanceUseCases
from .services.oauth import OAuthUseCases  # scaffold:oauth
from .services.settings import SettingsUseCases
from .tenancy import LOCAL_USER, reset_auth_mode, reset_user_id, set_auth_mode, set_user_id

SERVICE_USER = {"id": LOCAL_USER, "email": "", "name": "local", "hasPassword": False, "providers": []}


@dataclass(frozen=True)
class Principal:
    """Who is calling this request, as resolved from its credentials."""

    user_id: str
    mode: str  # "local" | "session" | "service" | "invalid"
    token: str = ""
    user: dict[str, Any] | None = None

    @property
    def authenticated(self) -> bool:
        return self.mode in ("session", "service")


def get_repo(request: Request) -> Repo:
    """Request-scoped repository from app state (falls back to the module default)."""
    return getattr(request.app.state, "repo", default_repo)


def get_clock(request: Request) -> Clock:
    """Request-scoped clock from app state (falls back to the module default)."""
    return getattr(request.app.state, "clock", default_clock)


def _supplied_token(request: Request) -> str:
    value = request.headers.get("authorization", "")
    if value.lower().startswith("bearer "):
        return value[7:]
    api_key = request.headers.get("x-api-key", "")
    if api_key:
        return api_key
    from .services.auth import session_cookie_name

    return request.cookies.get(session_cookie_name(), "")


def _static_token() -> str:
    return os.environ.get("STARTER_API_TOKEN", "")


def resolve_principal(request: Request, store: Repo) -> Principal:
    """Pure resolution (no enforcement): token → session user / service / invalid / local."""
    from .services import auth as auth_service

    supplied = _supplied_token(request)
    static = _static_token()
    if not supplied:
        return Principal(user_id=LOCAL_USER, mode="local")
    if static and hmac.compare_digest(supplied, static):
        return Principal(user_id=LOCAL_USER, mode="service", token=supplied, user=SERVICE_USER)
    user = auth_service.user_from_token(supplied, repo=store)
    if user:
        return Principal(user_id=user["id"], mode="session", token=supplied, user=auth_service.public_user(user))
    return Principal(user_id=LOCAL_USER, mode="invalid", token=supplied)


async def optional_principal(request: Request, store: Annotated[Repo, Depends(get_repo)]) -> AsyncIterator[Principal]:
    """Resolve identity without rejecting anyone (used by `/api/auth/me`)."""
    principal = resolve_principal(request, store)
    uid_token = set_user_id(principal.user_id)
    mode_token = set_auth_mode(principal.mode)
    repo_token = set_current_repo(store)
    try:
        yield principal
    finally:
        reset_current_repo(repo_token)
        reset_user_id(uid_token)
        reset_auth_mode(mode_token)


async def require_principal(request: Request, store: Annotated[Repo, Depends(get_repo)]) -> AsyncIterator[Principal]:
    """Enforce authentication according to env mode, then bind the tenant + auth mode."""
    from .services import auth as auth_service

    principal = resolve_principal(request, store)
    if principal.mode == "invalid":
        raise Unauthorized("Invalid or expired session — sign in again")
    if principal.mode == "local":
        if auth_service.auth_required():
            raise Unauthorized("Authentication required — sign in")
        if _static_token():
            raise Unauthorized("Unauthorized — send Authorization: Bearer <token>")
    uid_token = set_user_id(principal.user_id)
    mode_token = set_auth_mode(principal.mode)
    repo_token = set_current_repo(store)
    try:
        yield principal
    finally:
        reset_current_repo(repo_token)
        reset_user_id(uid_token)
        reset_auth_mode(mode_token)


def require_session(principal: Annotated[Principal, Depends(require_principal)]) -> Principal:
    """Only real account sessions (not local, service-token or invalid) pass."""
    if principal.mode != "session":
        raise Unauthorized("Sign in with an account to do that")
    return principal


# scaffold:admin:start
def require_admin(principal: Annotated[Principal, Depends(require_principal)]) -> Principal:
    """Owner-only: a real session whose email matches the admin allowlist."""
    if principal.mode == "session" and principal.user and is_admin_email(principal.user.get("email")):
        return principal
    raise Forbidden("Admin access only")
# scaffold:admin:end


RepoDep = Annotated[Repo, Depends(get_repo)]
ClockDep = Annotated[Clock, Depends(get_clock)]
PrincipalDep = Annotated[Principal, Depends(require_principal)]
OptionalPrincipalDep = Annotated[Principal, Depends(optional_principal)]
SessionDep = Annotated[Principal, Depends(require_session)]


def token_fingerprint(token: str) -> str:
    """Stable, non-reversible key for per-token rate limiting without resolving sessions."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------- use-case providers
# Each use case receives its repository (and clock where needed) from FastAPI DI, so routers
# depend on use-case objects rather than importing module-level functions that read globals.


def get_auth_use_cases(store: RepoDep) -> AuthUseCases:
    return AuthUseCases(store)


# scaffold:analytics:start
def get_analytics_use_cases(store: RepoDep, clk: ClockDep) -> AnalyticsUseCases:
    return AnalyticsUseCases(store, clk)
# scaffold:analytics:end


# scaffold:admin:start
def get_admin_use_cases(store: RepoDep, clk: ClockDep) -> AdminUseCases:
    return AdminUseCases(store, clk)
# scaffold:admin:end


# scaffold:oauth:start
def get_oauth_use_cases(store: RepoDep) -> OAuthUseCases:
    return OAuthUseCases(store)
# scaffold:oauth:end


def get_items_use_cases(store: RepoDep, clk: ClockDep) -> ItemUseCases:
    return ItemUseCases(store, clk)


def get_settings_use_cases(store: RepoDep) -> SettingsUseCases:
    return SettingsUseCases(store)


def get_maintenance_use_cases(store: RepoDep) -> MaintenanceUseCases:
    return MaintenanceUseCases(store)


def get_event_log_use_cases(store: RepoDep) -> EventLogUseCases:
    return EventLogUseCases(store)


# scaffold:agent:start
def get_agent_use_cases(store: RepoDep, clk: ClockDep) -> AgentUseCases:
    return AgentUseCases(store, clk)


def get_workflow_use_cases(store: RepoDep, clk: ClockDep) -> WorkflowUseCases:
    return WorkflowUseCases(store, clk)
# scaffold:agent:end


AuthUseCasesDep = Annotated[AuthUseCases, Depends(get_auth_use_cases)]
AnalyticsUseCasesDep = Annotated[AnalyticsUseCases, Depends(get_analytics_use_cases)]  # scaffold:analytics
AdminUseCasesDep = Annotated[AdminUseCases, Depends(get_admin_use_cases)]  # scaffold:admin
OAuthUseCasesDep = Annotated[OAuthUseCases, Depends(get_oauth_use_cases)]  # scaffold:oauth
ItemUseCasesDep = Annotated[ItemUseCases, Depends(get_items_use_cases)]
SettingsUseCasesDep = Annotated[SettingsUseCases, Depends(get_settings_use_cases)]
MaintenanceUseCasesDep = Annotated[MaintenanceUseCases, Depends(get_maintenance_use_cases)]
EventLogUseCasesDep = Annotated[EventLogUseCases, Depends(get_event_log_use_cases)]
AgentUseCasesDep = Annotated[AgentUseCases, Depends(get_agent_use_cases)]  # scaffold:agent
WorkflowUseCasesDep = Annotated[WorkflowUseCases, Depends(get_workflow_use_cases)]  # scaffold:agent
