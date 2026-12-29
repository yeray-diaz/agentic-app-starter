"""Daily email digest preferences + test-send routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ..config import APP_NAME
from ..dependencies import PrincipalDep, RepoDep, require_principal
from ..services import digest

router = APIRouter(prefix="/api/email", tags=["email"], dependencies=[Depends(require_principal)])


class EmailPrefsIn(BaseModel):
    enabled: bool = True
    hour: int = Field(default=7, ge=0, le=23)
    to: str = Field(default="", max_length=200)


def _principal_email(store: RepoDep, principal: PrincipalDep) -> str:
    if principal.user and principal.user.get("email"):
        return str(principal.user["email"])
    return digest.user_email(store, principal.user_id)


@router.get("/prefs")
def get_email_prefs(store: RepoDep, principal: PrincipalDep) -> dict[str, Any]:
    return digest.prefs_payload(store, default_to=_principal_email(store, principal))


@router.put("/prefs")
def put_email_prefs(body: EmailPrefsIn, store: RepoDep, principal: PrincipalDep) -> dict[str, Any]:
    default_to = _principal_email(store, principal)
    digest.save_prefs(store, body.model_dump(), default_to=default_to)
    return digest.prefs_payload(store, default_to=default_to)


@router.post("/test")
def send_test_email(store: RepoDep, principal: PrincipalDep) -> dict[str, Any]:
    default_to = _principal_email(store, principal)
    prefs = digest.get_prefs(store, default_to=default_to)
    recipient = prefs["to"] or default_to
    html, text = digest.render_digest(digest.sample_digest(APP_NAME), app_name=APP_NAME)
    result = digest.send_email(recipient, f"{APP_NAME} — daily digest test", html, text, repo=store, kind="test")
    return {"ok": bool(result.get("ok")), "provider": result.get("provider"), "to": recipient, "error": result.get("error", "")}
