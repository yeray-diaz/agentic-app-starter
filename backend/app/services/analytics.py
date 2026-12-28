"""First-party, cookie-free product analytics.

Stores anonymous pageviews and a fixed allowlist of product-funnel events in the global
`analytics_events` collection (never tenant workspace content). No IP address, user agent,
email, item title or agent text is stored.

- A random visitor id (`visitorId`) is generated in the browser and kept in localStorage.
- When the caller has a valid account session, the event is linked by account id
  (`userId`) and removed when the account is deleted.
- Events expire after `STARTER_ANALYTICS_RETENTION_DAYS` (default 180): MongoDB uses a
  TTL index on `ts`; the JSON fallback prunes on write.
"""

from __future__ import annotations

import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

from ..clock import Clock
from ..repository import Repo

COLLECTION = "analytics_events"
MAX_BATCH = 25
MAX_PROPS = 8
MAX_PROP_KEY = 32
MAX_PROP_VALUE = 80

# Only these names are stored; anything else is ignored (keeps the public endpoint from
# filling the database with arbitrary junk). Keep in sync with frontend/src/lib/analytics.ts.
ALLOWED_EVENTS: frozenset[str] = frozenset(
    {
        "pageview",
        "auth_tab_switched",
        "oauth_clicked",
        "auth_completed",
        "onboarding_completed",
        "item_created",
        "item_completed",
        "item_deleted",
        "agent_message_sent",
        "export_downloaded",
        "account_deleted",
        "data_reset",
    }
)


def retention_days() -> int:
    try:
        return max(1, min(3650, int(os.environ.get("STARTER_ANALYTICS_RETENTION_DAYS", "180"))))
    except ValueError:
        return 180


def _clean_path(path: str) -> str:
    raw = (path or "/").split("?", 1)[0].split("#", 1)[0].strip()
    if not raw.startswith("/"):
        raw = "/" + raw
    raw = re.sub(r"^/items/[^/]+", "/items/:id", raw)
    return raw[:160]


def _referrer_host(referrer: str) -> str:
    if not referrer:
        return ""
    try:
        return (urlsplit(referrer).netloc or "").lower()[:100]
    except ValueError:
        return ""


def _clean_visitor_id(value: str) -> str:
    cleaned = "".join(ch for ch in (value or "") if ch.isalnum() or ch in "-_")[:64]
    return cleaned or "anon"


def _clean_props(props: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in list((props or {}).items())[:MAX_PROPS]:
        if not isinstance(key, str) or not key.isidentifier() or len(key) > MAX_PROP_KEY:
            continue
        if isinstance(value, bool):
            out[key] = value
        elif isinstance(value, (int, float)):
            if isinstance(value, float):
                out[key] = round(value, 4)
            else:
                out[key] = value
        elif isinstance(value, str):
            out[key] = value[:MAX_PROP_VALUE]
    return out


class AnalyticsUseCases:
    """Ingest first-party analytics events and aggregate them for the operator report."""

    def __init__(self, repo: Repo, clock: Clock) -> None:
        self.repo = repo
        self.clock = clock

    def ingest(self, events: list[Any], user_id: str | None = None) -> dict[str, Any]:
        now = self.clock.now(self.repo).astimezone(timezone.utc)
        at = now.isoformat(timespec="seconds")
        accepted = 0
        for ev in events[:MAX_BATCH]:
            name = (getattr(ev, "name", "") or "").strip()
            if name not in ALLOWED_EVENTS:
                continue
            self.repo.insert(
                COLLECTION,
                {
                    "name": name,
                    "path": _clean_path(getattr(ev, "path", "/")),
                    "referrer": _referrer_host(getattr(ev, "referrer", "")),
                    "visitorId": _clean_visitor_id(getattr(ev, "visitorId", "")),
                    "props": _clean_props(getattr(ev, "props", {}) or {}),
                    "at": at,
                    "ts": now,  # MongoDB TTL index
                    "userId": user_id,
                },
            )
            accepted += 1
        if accepted and not self.repo.mongo:
            self._prune_json(now)
        return {"ok": True, "accepted": accepted}

    def _prune_json(self, now: datetime) -> None:
        cutoff = (now - timedelta(days=retention_days())).isoformat(timespec="seconds")
        for row in self.repo.list_global(COLLECTION):
            if str(row.get("at", "")) < cutoff:
                self.repo.delete(COLLECTION, row["id"])

    def summary(self, days: int = 7) -> dict[str, Any]:
        """Aggregate the last `days` UTC days (including today) for the operator report."""
        days = max(1, min(90, int(days)))
        now = self.clock.now(self.repo).astimezone(timezone.utc)
        today = now.date()
        start_day = today - timedelta(days=days - 1)
        cutoff = datetime.combine(start_day, datetime.min.time(), tzinfo=timezone.utc)

        rows: list[tuple[datetime, dict[str, Any]]] = []
        for r in self.repo.list_global(COLLECTION):
            try:
                at = datetime.fromisoformat(str(r.get("at", "")))
            except ValueError:
                continue
            if at.tzinfo is None:
                at = at.replace(tzinfo=timezone.utc)
            at = at.astimezone(timezone.utc)
            if at >= cutoff:
                rows.append((at, r))

        daily: dict[str, dict[str, Any]] = {}
        for i in range(days):
            d = (start_day + timedelta(days=i)).isoformat()
            daily[d] = {"date": d, "pageviews": 0, "events": 0, "visitors": set()}
        pages: dict[str, dict[str, Any]] = {}
        referrers: dict[str, int] = {}
        event_counts: dict[str, int] = {}
        breakdowns: dict[str, dict[str, dict[str, int]]] = {}
        visitors: set[str] = set()
        signed_in = 0
        total_pvs = 0
        total_events = 0

        for at, r in rows:
            name = str(r.get("name", ""))
            if name not in ALLOWED_EVENTS:
                continue
            day_key = at.date().isoformat()
            bucket = daily.get(day_key)
            visitor = str(r.get("visitorId") or r.get("userId") or "anon")
            visitors.add(visitor)
            if r.get("userId"):
                signed_in += 1
            if bucket is not None:
                bucket["visitors"].add(visitor)
            event_counts[name] = event_counts.get(name, 0) + 1
            if name == "pageview":
                total_pvs += 1
                path = str(r.get("path") or "/")
                entry = pages.setdefault(path, {"path": path, "pageviews": 0, "visitors": set()})
                entry["pageviews"] += 1
                entry["visitors"].add(visitor)
                if bucket is not None:
                    bucket["pageviews"] += 1
                host = str(r.get("referrer") or "")
                if host:
                    referrers[host] = referrers.get(host, 0) + 1
            else:
                total_events += 1
                if bucket is not None:
                    bucket["events"] += 1
            for key, value in (r.get("props") or {}).items():
                if not isinstance(key, str):
                    continue
                val = str(value)[:80]
                by_prop = breakdowns.setdefault(name, {}).setdefault(key, {})
                by_prop[val] = by_prop.get(val, 0) + 1

        return {
            "ok": True,
            "days": days,
            "from": start_day.isoformat(),
            "to": today.isoformat(),
            "generatedAt": now.isoformat(timespec="seconds"),
            "retentionDays": retention_days(),
            "totals": {
                "pageviews": total_pvs,
                "events": total_events,
                "visitors": len(visitors),
                "signedInEvents": signed_in,
            },
            "daily": [
                {"date": d, "pageviews": v["pageviews"], "events": v["events"], "visitors": len(v["visitors"])} for d, v in daily.items()
            ],
            "pages": sorted(
                ({"path": p["path"], "pageviews": p["pageviews"], "visitors": len(p["visitors"])} for p in pages.values()),
                key=lambda p: (-p["pageviews"], p["path"]),
            )[:20],
            "referrers": [{"host": h, "pageviews": n} for h, n in sorted(referrers.items(), key=lambda kv: (-kv[1], kv[0]))[:10]],
            "eventCounts": dict(sorted(event_counts.items(), key=lambda kv: (-kv[1], kv[0]))),
            "breakdowns": breakdowns,
        }
