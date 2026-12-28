"""Google Calendar read-only connection status, sync and disconnect."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from ..dependencies import OAuthUseCasesDep, RepoDep, require_principal
from ..services import google_calendar
from ..services.oauth import OAuthError
from ..tenancy import current_user_id

router = APIRouter(prefix="/api/calendar", tags=["calendar"], dependencies=[Depends(require_principal)])


def _base(request: Request) -> str:
    return str(request.base_url).rstrip("/")


@router.get("/status")
def calendar_status(store: RepoDep) -> dict:
    return google_calendar.status(store)


@router.post("/google/connect-url")
def calendar_connect_url(request: Request, oauth: OAuthUseCasesDep) -> dict:
    try:
        return {"url": oauth.start_calendar_url(_base(request), current_user_id())}
    except OAuthError as exc:
        raise HTTPException(status_code=400, detail=exc.detail) from None


@router.post("/sync")
def calendar_sync(store: RepoDep) -> dict:
    try:
        google_calendar.sync_events(store)
    except google_calendar.CalendarError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return google_calendar.status(store, auto_sync=False)


@router.post("/disconnect")
def calendar_disconnect(store: RepoDep) -> dict:
    return google_calendar.disconnect(store)
