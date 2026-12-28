"""Owner-only operator console API (`/api/admin/*`).

Every route requires an authenticated account session whose email is in the admin allowlist
(`STARTER_ADMIN_EMAILS`, empty by default = disabled). No local workspace, static service token
or non-admin account can read these endpoints.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from ..dependencies import AdminUseCasesDep, require_admin

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])


@router.get("/overview")
def admin_overview(admin: AdminUseCasesDep) -> dict:
    return admin.overview()


@router.get("/users")
def admin_users(admin: AdminUseCasesDep) -> dict:
    return admin.users()


@router.get("/events")
def admin_events(
    admin: AdminUseCasesDep,
    limit: int = Query(default=100, ge=1, le=500),
    type: str = Query(default="", max_length=80),
    userId: str = Query(default="", max_length=64),
) -> dict:
    return admin.events(limit=limit, event_type=type, user_id=userId)


# scaffold:analytics:start
@router.get("/analytics")
def admin_analytics(admin: AdminUseCasesDep, days: int = Query(default=7, ge=1, le=90)) -> dict:
    return admin.analytics(days)
# scaffold:analytics:end


# scaffold:agent:start
@router.get("/tool-calls")
def admin_tool_calls(
    admin: AdminUseCasesDep,
    limit: int = Query(default=100, ge=1, le=500),
    tool: str = Query(default="", max_length=80),
) -> dict:
    return admin.tool_calls(limit=limit, tool=tool)
# scaffold:agent:end
