"""First-party analytics endpoints.

- `POST /api/analytics/events` — public, rate-limited ingestion used by the browser tracker.
- `GET /api/analytics/summary` — operator-only aggregation, protected by
  `STARTER_ANALYTICS_TOKEN` (Bearer or `X-Analytics-Token`).
"""

from __future__ import annotations

import hmac
import os
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ..dependencies import AnalyticsUseCasesDep, OptionalPrincipalDep

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


class AnalyticsEventIn(BaseModel):
    name: str = Field(max_length=40)
    path: str = Field(default="/", max_length=200)
    referrer: str = Field(default="", max_length=300)
    visitorId: str = Field(default="", max_length=64)
    props: dict[str, Any] = Field(default_factory=dict)


class AnalyticsBatchIn(BaseModel):
    events: list[AnalyticsEventIn] = Field(default_factory=list, max_length=25)


def require_analytics_token(request: Request) -> None:
    expected = os.environ.get("STARTER_ANALYTICS_TOKEN", "").strip()
    if not expected:
        raise HTTPException(status_code=503, detail="Analytics reporting is not configured")
    raw = request.headers.get("authorization", "")
    supplied = raw[7:] if raw.lower().startswith("bearer ") else request.headers.get("x-analytics-token", "")
    if not supplied or not hmac.compare_digest(supplied, expected):
        raise HTTPException(status_code=401, detail="Invalid analytics token")


@router.post("/events")
def ingest_events(body: AnalyticsBatchIn, principal: OptionalPrincipalDep, analytics: AnalyticsUseCasesDep) -> dict:
    """Accept anonymous pageviews / product events; anonymously when there is no session."""
    user_id = principal.user_id if principal.mode == "session" else None
    return analytics.ingest(body.events, user_id)


@router.get("/summary", dependencies=[Depends(require_analytics_token)])
def analytics_summary(analytics: AnalyticsUseCasesDep, days: int = Query(default=7, ge=1, le=90)) -> dict:
    return analytics.summary(days)
