"""Opt-in Web Push reminders (prefs, browser subscriptions, test send)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..dependencies import RepoDep, require_principal
from ..services import reminders

router = APIRouter(prefix="/api/push", tags=["push"], dependencies=[Depends(require_principal)])


class PushPrefsIn(BaseModel):
    enabled: bool
    time: str = Field(default=reminders.DEFAULT_TIME, max_length=5)


class PushSubscriptionIn(BaseModel):
    endpoint: str = Field(min_length=8, max_length=4096)
    keys: dict[str, str] = Field(default_factory=dict)
    expirationTime: float | None = None


class PushEndpointIn(BaseModel):
    endpoint: str = Field(min_length=8, max_length=4096)


def _response(store) -> dict:
    cfg = reminders.push_config()
    prefs = reminders.get_prefs(store)
    return {
        "configured": cfg["configured"],
        "publicKey": cfg["publicKey"],
        "enabled": prefs["enabled"],
        "time": prefs["time"],
        "timezone": prefs["timezone"],
        "subscriptions": prefs["subscriptions"],
    }


@router.get("/prefs")
def get_push_prefs(store: RepoDep) -> dict:
    return _response(store)


@router.put("/prefs")
def put_push_prefs(body: PushPrefsIn, store: RepoDep) -> dict:
    try:
        reminders.save_prefs(store, enabled=body.enabled, time=body.time)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return _response(store)


@router.post("/subscriptions")
def add_push_subscription(body: PushSubscriptionIn, request: Request, store: RepoDep) -> dict:
    try:
        count = reminders.add_subscription(store, body.model_dump(), request.headers.get("user-agent", ""))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"ok": True, "subscriptions": count}


@router.delete("/subscriptions")
def remove_push_subscription(body: PushEndpointIn, store: RepoDep) -> dict:
    count = reminders.remove_subscription(store, body.endpoint)
    return {"ok": True, "subscriptions": count}


@router.post("/test")
def test_push(store: RepoDep) -> dict:
    try:
        result = reminders.send_test(store)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"ok": result["sent"] > 0, **result}
