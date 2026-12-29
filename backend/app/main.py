"""FastAPI application factory.

`create_app()` wires the app: request-id/timing/rate-limit middleware, CORS, routers, exception
handlers and a lifespan that runs migrations and (optionally) the push reminder loop. Uvicorn
imports the module-level `app = create_app()`; tests can build isolated apps or override
`app.state.repo` / `app.state.clock`.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
import uuid
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from . import ratelimit
from .clock import clock as app_clock
from .config import APP_NAME, APP_VERSION
from .dependencies import MaintenanceUseCasesDep, PrincipalDep, RepoDep, token_fingerprint
from .errors import DomainError
from .eventlog import install_event_log
from .migrations import current_version, run_migrations
from .models import ResetOut
from .repository import repo as default_repo
from .request_context import reset_request_id, set_request_id
from .routers import (
    admin,  # scaffold:admin
    agent as agent_router,  # scaffold:agent
    analytics,  # scaffold:analytics
    auth,
    calendar as calendar_router,  # scaffold:calendar
    email as email_router,
    events,
    items,
    push,  # scaffold:push
    settings,
    workflows,  # scaffold:agent
)
from .services import auth as auth_service
from .services import oauth as oauth_service  # scaffold:oauth
from .services import reminders  # scaffold:push
from .services import workflows as workflow_service  # scaffold:agent

log = logging.getLogger("starter.http")

# Rate-limit buckets keyed by client IP instead of by supplied token (credential/callback traffic).
IP_RATE_LIMIT_BUCKETS = {
    "auth",
    "oauth",  # scaffold:oauth
    "analytics",  # scaffold:analytics
    "agent_tool",  # scaffold:agent
}


def _configure_logging() -> None:
    logging.basicConfig(
        level=os.environ.get("STARTER_LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # scaffold:oauth:start
    # Dev OAuth accepts any email without a password; combined with "accounts required" on a
    # public host that would let anyone into any workspace. Fail closed on this misconfiguration.
    if auth_service.auth_required() and oauth_service.dev_mode_enabled():
        raise RuntimeError(
            "Refusing to start: STARTER_OAUTH_DEV=1 cannot be combined with STARTER_REQUIRE_AUTH=1. "
            "Dev OAuth is for local development only — unset it in production."
        )
    # scaffold:oauth:end
    run_migrations(app.state.repo)
    # scaffold:push:start
    task: asyncio.Task | None = None
    if reminders.loop_enabled():
        task = asyncio.create_task(reminders.reminder_loop(app.state.repo))
        log.info("reminder loop started (every %.0fs)", reminders.interval_seconds())
    # scaffold:push:end
    # scaffold:agent:start
    workflow_task: asyncio.Task | None = None
    if workflow_service.loop_enabled():
        workflow_task = asyncio.create_task(workflow_service.workflow_loop(app.state.repo))
        log.info("workflow loop started (every %.0fs)", workflow_service.interval_seconds())
    # scaffold:agent:end
    try:
        yield
    finally:
        log.info("shutting down")
        # scaffold:push:start
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        # scaffold:push:end
        # scaffold:agent:start
        if workflow_task is not None:
            workflow_task.cancel()
            try:
                await workflow_task
            except asyncio.CancelledError:
                pass
        # scaffold:agent:end


def _supplied_token(request: Request) -> str:
    value = request.headers.get("authorization", "")
    return value[7:] if value.lower().startswith("bearer ") else request.headers.get("x-api-key", "")


def _cors_origins() -> list[str]:
    """Explicit origins only. Same-origin production (Caddy) needs no CORS; localhost stays dev-only."""
    origins: list[str] = []
    for part in os.environ.get("STARTER_APP_URL", "").split(","):
        origin = part.strip().rstrip("/")
        if origin:
            origins.append(origin)
    if not auth_service.auth_required():
        origins += ["http://localhost:5173", "http://127.0.0.1:5173"]
    return list(dict.fromkeys(origins))


class ResetIn(BaseModel):
    keepSettings: bool = True


def create_app() -> FastAPI:
    _configure_logging()
    application = FastAPI(title=APP_NAME, version=APP_VERSION, lifespan=lifespan)
    # Request-scoped dependencies (get_repo / get_clock) read these; tests can override them via
    # app.dependency_overrides or replace app.state.repo.
    application.state.repo = default_repo
    application.state.clock = app_clock
    install_event_log()

    @application.exception_handler(DomainError)
    def _domain_error(_: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    @application.middleware("http")
    async def observe_and_limit(request: Request, call_next):
        """Request IDs, timing, access logs, rate limiting, catch-all errors.

        Authentication and tenant resolution live in FastAPI dependencies (`app.dependencies`),
        not here; rate limiting keys per-token traffic by a hash of the supplied credential so it
        does not need to resolve sessions.
        """
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        start = time.perf_counter()
        path = request.url.path
        method = request.method
        req_token = set_request_id(request_id)

        try:
            if path.startswith("/api/") and method != "OPTIONS" and ratelimit.enabled() and path not in ("/api/health", "/api/ready"):
                bucket, limit, window = ratelimit.classify(method, path)
                client_ip = request.client.host if request.client else "unknown"
                supplied = _supplied_token(request)
                if bucket in IP_RATE_LIMIT_BUCKETS or not supplied:
                    rate_key = f"ip:{client_ip}"
                else:
                    rate_key = f"token:{token_fingerprint(supplied)}"
                allowed, retry_after = ratelimit.tick(bucket, rate_key, limit, window)
                if not allowed:
                    duration = round((time.perf_counter() - start) * 1000, 1)
                    log.info("%s %s -> 429 %.1fms rid=%s", method, path, duration, request_id)
                    return JSONResponse(
                        status_code=429,
                        content={"detail": "Too many requests — please slow down and try again shortly."},
                        headers={"Retry-After": str(retry_after), "X-Request-ID": request_id, "X-Response-Time-ms": str(duration)},
                    )

            try:
                response = await call_next(request)
            except Exception:  # noqa: BLE001
                log.exception("unhandled error rid=%s %s %s", request_id, method, path)
                response = JSONResponse(status_code=500, content={"detail": "Internal server error", "requestId": request_id})

            duration_ms = round((time.perf_counter() - start) * 1000, 1)
            response.headers["X-Request-ID"] = request_id
            response.headers["X-Response-Time-ms"] = str(duration_ms)
            if path.startswith("/api/"):
                log.info("%s %s -> %s %.1fms rid=%s", method, path, response.status_code, duration_ms, request_id)
            return response
        finally:
            reset_request_id(req_token)

    # CORS added after the middleware above so it wraps it (401/429/500 responses keep CORS headers too).
    application.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins(),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    for r in (
        auth.router,
        admin.router,  # scaffold:admin
        agent_router.tool_router,  # scaffold:agent
        agent_router.router,  # scaffold:agent
        workflows.router,  # scaffold:agent
        analytics.router,  # scaffold:analytics
        settings.router,
        items.router,
        push.router,  # scaffold:push
        email_router.router,
        calendar_router.router,  # scaffold:calendar
        events.router,
    ):
        application.include_router(r)

    @application.get("/api/health")
    def health() -> dict:
        """Liveness: the process is up (never touches storage)."""
        return {
            "ok": True,
            "service": APP_NAME,
            "version": APP_VERSION,
            "docs": "/docs",
            "schemaVersion": current_version(application.state.repo),
            "authRequired": auth_service.auth_required(),
        }

    @application.get("/api/ready")
    def ready(store: RepoDep):
        """Readiness: process up AND storage reachable/writable (used by container healthchecks + uptime checks)."""
        try:
            store.ping()
            return {"ok": True, "storage": "mongo" if store.mongo else "json", "schemaVersion": current_version(store)}
        except Exception:  # noqa: BLE001
            log.exception("readiness check failed")
            return JSONResponse(status_code=503, content={"ok": False, "detail": "Storage unavailable"})

    @application.get("/api/export")
    def export_all(use_cases: MaintenanceUseCasesDep, _principal: PrincipalDep) -> dict:
        """Full JSON backup of the current user's data (never credentials or sessions)."""
        return use_cases.export()

    @application.post("/api/reset", response_model=ResetOut)
    def reset_all(body: ResetIn, use_cases: MaintenanceUseCasesDep, _principal: PrincipalDep) -> dict:
        """Start fresh: wipe the current user's workspace content (keeps settings/device prefs by default)."""
        return use_cases.reset(body.keepSettings)

    return application


app = create_app()
