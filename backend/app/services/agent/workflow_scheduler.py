"""Shared scheduled workflow runner (daily brief + weekly review).

Apps pass domain callbacks (`daily_brief`, `weekly_review`) and an env prefix; the runner handles
per-user local timezones, once-per-day / once-per-ISO-week throttling in `workflow_runs`, and
best-effort retries. Failed attempts are recorded so an unconfigured agent does not retry every
minute. Optional gates (`daily_when`, `weekly_when`, or `has_activity` for weekly) skip a run
without recording it when the workspace has no activity to review.
"""

from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ...clock import clock
from ...config import DEFAULT_TIMEZONE
from ...repository import Repo, repo as default_repo
from ...tenancy import LOCAL_USER, run_as

log = logging.getLogger("starter.workflows")
RUNS = "workflow_runs"


def _env(prefix: str, name: str, default: str = "") -> str:
    return os.environ.get(f"{prefix}_{name}", default).strip()


def loop_enabled(prefix: str = "STARTER") -> bool:
    return _env(prefix, "WORKFLOW_LOOP", "1").lower() not in ("0", "false", "no", "off")


def interval_seconds(prefix: str = "STARTER") -> float:
    try:
        return max(15.0, float(_env(prefix, "WORKFLOW_INTERVAL_SECONDS", "60") or 60))
    except ValueError:
        return 60.0


def _env_int(prefix: str, name: str, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(_env(prefix, name, str(default)) or default)))
    except ValueError:
        return default


def weekly_day(prefix: str = "STARTER") -> int:
    return _env_int(prefix, "WEEKLY_REVIEW_DAY", 6, 0, 6)  # Monday=0 … Sunday=6


def weekly_hour(prefix: str = "STARTER") -> int:
    return _env_int(prefix, "WEEKLY_REVIEW_HOUR", 18, 0, 23)


def daily_hour(prefix: str = "STARTER") -> int:
    return _env_int(prefix, "DAILY_BRIEF_HOUR", 7, 0, 23)


def _local_now(now_utc: datetime, tz_name: str) -> datetime:
    try:
        tz = ZoneInfo(tz_name or DEFAULT_TIMEZONE)
    except (ZoneInfoNotFoundError, ValueError):
        tz = ZoneInfo(DEFAULT_TIMEZONE)
    return now_utc.astimezone(tz)


def _has_run(store: Repo, key: str) -> bool:
    return any(r.get("key") == key for r in store.list(RUNS))


def _record_run(store: Repo, key: str, now: datetime, status: str = "ok") -> None:
    store.upsert_by(
        RUNS,
        {"key": key},
        {"key": key, "status": status, "ranAt": now.isoformat(timespec="seconds"), "updatedAt": now.isoformat(timespec="seconds")},
    )


def run_due_workflows(
    now_utc: datetime | None = None,
    repo: Repo | None = None,
    *,
    prefix: str = "STARTER",
    daily_brief: Callable[[], Any] | None = None,
    weekly_review: Callable[[], Any] | None = None,
    daily_email: Callable[[], Any] | None = None,
    has_activity: Callable[[Repo], bool] | None = None,
    daily_when: Callable[[Repo], bool] | None = None,
    weekly_when: Callable[[Repo], bool] | None = None,
) -> dict[str, int]:
    """Run due workflow callbacks inside each tenant context. Safe to call repeatedly."""
    store = repo or default_repo
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now = now.astimezone(timezone.utc)
    stats = {"users": 0, "dailyBriefs": 0, "dailyEmails": 0, "weeklyReviews": 0, "failed": 0}

    users = [str(u.get("id") or "") for u in store.list_global("users") if u.get("id")]
    targets = users or [LOCAL_USER]
    for uid in targets:
        with run_as(uid):
            stats["users"] += 1
            local_now = _local_now(now, clock.tz_name(store))
            today = local_now.date().isoformat()

            # ---- daily brief (pre-warm the dashboard insight cache) ----
            daily_key = f"daily_brief:{today}"
            if daily_brief is not None and local_now.hour >= daily_hour(prefix) and not _has_run(store, daily_key):
                if daily_when is None or daily_when(store):
                    try:
                        daily_brief()
                        _record_run(store, daily_key, now)
                        stats["dailyBriefs"] += 1
                    except Exception as exc:  # noqa: BLE001 — best-effort
                        stats["failed"] += 1
                        log.warning("daily brief workflow failed for user %s: %s", uid, exc)
                        _record_run(store, daily_key, now, "failed")

            # ---- daily email digest (callback checks user prefs/hour and returns truthy when sent) ----
            email_key = f"daily_email:{today}"
            if daily_email is not None and not _has_run(store, email_key):
                try:
                    sent = daily_email()
                    if sent:
                        _record_run(store, email_key, now)
                        stats["dailyEmails"] += 1
                except Exception as exc:  # noqa: BLE001 — best-effort
                    stats["failed"] += 1
                    log.warning("daily email workflow failed for user %s: %s", uid, exc)
                    _record_run(store, email_key, now, "failed")

            # ---- weekly adaptive review ----
            iso = local_now.date().isocalendar()
            week_key = f"weekly_review:{iso.year}-W{iso.week:02d}"
            if weekly_review is not None and local_now.weekday() == weekly_day(prefix) and local_now.hour >= weekly_hour(prefix) and not _has_run(store, week_key):
                gate = weekly_when if weekly_when is not None else has_activity
                if gate is None or gate(store):
                    try:
                        weekly_review()
                        _record_run(store, week_key, now)
                        stats["weeklyReviews"] += 1
                    except Exception as exc:  # noqa: BLE001 — best-effort
                        stats["failed"] += 1
                        log.warning("weekly review workflow failed for user %s: %s", uid, exc)
                        _record_run(store, week_key, now, "failed")
    return stats


async def workflow_loop(
    repo: Repo | None = None,
    *,
    prefix: str = "STARTER",
    daily_brief: Callable[[], Any] | None = None,
    weekly_review: Callable[[], Any] | None = None,
    daily_email: Callable[[], Any] | None = None,
    has_activity: Callable[[Repo], bool] | None = None,
    daily_when: Callable[[Repo], bool] | None = None,
    weekly_when: Callable[[Repo], bool] | None = None,
    interval: float | None = None,
) -> None:
    store = repo or default_repo
    wait = interval or interval_seconds(prefix)
    while True:
        try:
            await asyncio.to_thread(
                run_due_workflows,
                None,
                store,
                prefix=prefix,
                daily_brief=daily_brief,
                weekly_review=weekly_review,
                daily_email=daily_email,
                has_activity=has_activity,
                daily_when=daily_when,
                weekly_when=weekly_when,
            )
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("workflow loop failed")
        await asyncio.sleep(wait)


__all__ = [
    "RUNS",
    "daily_hour",
    "interval_seconds",
    "loop_enabled",
    "run_due_workflows",
    "weekly_day",
    "weekly_hour",
    "workflow_loop",
]
