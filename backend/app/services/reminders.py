"""Opt-in Web Push reminder scheduler (generic example: daily open-items reminder).

Users choose a time in Settings → Reminders; the backend stores a per-user preference, a
browser Web Push subscription (endpoint + encryption keys) and sends at most one notification
per local day at that time if the user still has open items that are due today or overdue.

Customize the reminder condition in `_pending_items` / `reminder_payload` for your domain.

- Sending uses VAPID (STARTER_VAPID_PUBLIC_KEY / _PRIVATE_KEY / _SUBJECT) through pywebpush.
- A single-process background loop checks due reminders every `STARTER_REMINDER_INTERVAL_SECONDS`
  (default 60s). The Docker backend runs one uvicorn worker; set STARTER_REMINDER_LOOP=0 to disable
  the loop (e.g. tests or an external scheduler). `run_due_reminders` is also callable from a cron job.
- All reads/writes happen inside the user's tenant context when iterating users, so subscriptions
  and prefs are scoped and removed with account deletion.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..config import DEFAULT_TIMEZONE
from ..repository import Repo, current_repo, repo as default_repo
from ..tenancy import run_as

log = logging.getLogger("starter.reminders")

DEFAULT_TIME = "09:00"
DEFAULT_SUBJECT = "mailto:you@example.com"
MAX_SUBSCRIPTIONS = 10
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


# --------------------------------------------------------------------------- config


def push_config() -> dict[str, Any]:
    pub = os.environ.get("STARTER_VAPID_PUBLIC_KEY", "").strip()
    priv = os.environ.get("STARTER_VAPID_PRIVATE_KEY", "").strip()
    subject = os.environ.get("STARTER_VAPID_SUBJECT", "").strip() or DEFAULT_SUBJECT
    return {"configured": bool(pub and priv), "publicKey": pub or None, "privateKey": priv, "subject": subject}


def loop_enabled() -> bool:
    raw = os.environ.get("STARTER_REMINDER_LOOP", "1").strip().lower()
    if raw in ("0", "false", "no", "off"):
        return False
    return bool(push_config()["configured"])


def interval_seconds() -> float:
    try:
        value = float(os.environ.get("STARTER_REMINDER_INTERVAL_SECONDS", "60"))
    except ValueError:
        value = 60.0
    return max(10.0, min(value, 3600.0))


def validate_time(value: str) -> str:
    raw = str(value or "").strip()
    if not _TIME_RE.match(raw):
        raise ValueError("Reminder time must be HH:MM (24-hour)")
    return raw


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --------------------------------------------------------------------------- prefs + subscriptions


def get_prefs(repo: Repo | None = None) -> dict[str, Any]:
    store = repo or current_repo()
    rows = store.list("notification_prefs")
    row = rows[0] if rows else {}
    settings = store.list("settings")
    tz = str((settings[0].get("timezone") if settings else None) or DEFAULT_TIMEZONE)
    try:
        ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        tz = DEFAULT_TIMEZONE
    return {
        "enabled": bool(row.get("enabled", False)),
        "time": str(row.get("time") or DEFAULT_TIME),
        "timezone": tz,
        "lastSentDate": row.get("lastSentDate"),
        "lastSentAt": row.get("lastSentAt"),
        "subscriptions": len(store.list("push_subscriptions")),
    }


def save_prefs(repo: Repo | None, *, enabled: bool, time: str) -> dict[str, Any]:
    store = repo or current_repo()
    time = validate_time(time)
    if enabled and not push_config()["configured"]:
        raise ValueError("Push reminders are not configured on this server (missing VAPID keys).")
    rows = store.list("notification_prefs")
    existing = rows[0] if rows else {}
    doc = {"enabled": bool(enabled), "time": time, "updatedAt": _now_iso()}
    if existing.get("lastSentDate"):
        doc["lastSentDate"] = existing["lastSentDate"]
    if existing.get("lastSentAt"):
        doc["lastSentAt"] = existing["lastSentAt"]
    store.upsert_by("notification_prefs", {}, doc)
    return get_prefs(store)


def _clean_subscription(payload: dict[str, Any]) -> dict[str, Any]:
    endpoint = str(payload.get("endpoint") or "").strip()
    if not endpoint or len(endpoint) > 4096 or not endpoint.lower().startswith("https://"):
        raise ValueError("A valid HTTPS push subscription endpoint is required.")
    keys = payload.get("keys") if isinstance(payload.get("keys"), dict) else {}
    p256dh = str(keys.get("p256dh") or "").strip()
    auth = str(keys.get("auth") or "").strip()
    if not p256dh or not auth or len(p256dh) > 512 or len(auth) > 512:
        raise ValueError("Push subscription keys (p256dh, auth) are required.")
    return {"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth}}


def add_subscription(repo: Repo | None, payload: dict[str, Any], user_agent: str = "") -> int:
    store = repo or current_repo()
    clean = _clean_subscription(payload)
    now = _now_iso()
    rows = store.list("push_subscriptions")
    existing = next((r for r in rows if r.get("endpoint") == clean["endpoint"]), None)
    if existing:
        store.update(
            "push_subscriptions",
            existing["id"],
            {"keys": clean["keys"], "userAgent": str(user_agent or "")[:200], "updatedAt": now},
        )
    else:
        # Keep the most recent MAX_SUBSCRIPTIONS devices per user.
        if len(rows) >= MAX_SUBSCRIPTIONS:
            oldest = sorted(rows, key=lambda r: str(r.get("createdAt") or ""))[: len(rows) - MAX_SUBSCRIPTIONS + 1]
            for row in oldest:
                store.delete("push_subscriptions", row["id"])
        store.insert(
            "push_subscriptions",
            {
                "endpoint": clean["endpoint"],
                "keys": clean["keys"],
                "userAgent": str(user_agent or "")[:200],
                "createdAt": now,
                "updatedAt": now,
            },
        )
    return len(store.list("push_subscriptions"))


def remove_subscription(repo: Repo | None, endpoint: str) -> int:
    store = repo or current_repo()
    endpoint = str(endpoint or "").strip()
    for row in store.list("push_subscriptions"):
        if row.get("endpoint") == endpoint:
            store.delete("push_subscriptions", row["id"])
    return len(store.list("push_subscriptions"))


def subscriptions(repo: Repo | None = None) -> list[dict[str, Any]]:
    store = repo or current_repo()
    return sorted(store.list("push_subscriptions"), key=lambda r: str(r.get("createdAt") or ""))


# --------------------------------------------------------------------------- delivery


def reminder_payload(today_iso: str, pending: int = 1) -> dict[str, str]:
    noun = "item" if pending == 1 else "items"
    return {
        "title": "Open items waiting",
        "body": f"You have {pending} open {noun} due today or earlier. Open Starter to review them.",
        "url": "/",
        "tag": f"daily-items:{today_iso}",
    }


def deliver(subscription: dict[str, Any], payload: dict[str, Any], cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """Send one Web Push notification; returns {ok, remove, status?, error?}. Never raises."""
    config = cfg or push_config()
    if not config.get("configured"):
        return {"ok": False, "remove": False, "error": "not-configured"}
    try:
        from pywebpush import webpush

        webpush(
            subscription_info={"endpoint": subscription.get("endpoint"), "keys": subscription.get("keys") or {}},
            data=json.dumps(payload, ensure_ascii=False),
            vapid_private_key=config["privateKey"],
            vapid_claims={"sub": config["subject"]},
            ttl=3600,
            timeout=10,
        )
        return {"ok": True, "remove": False}
    except Exception as exc:  # noqa: BLE001
        status = None
        response = getattr(exc, "response", None)
        if response is not None:
            status = getattr(response, "status_code", None)
        remove = status in (404, 410)
        return {"ok": False, "remove": remove, "status": status, "error": str(exc)[:300]}


def send_test(repo: Repo | None = None) -> dict[str, int]:
    store = repo or current_repo()
    cfg = push_config()
    if not cfg["configured"]:
        raise ValueError("Push reminders are not configured on this server (missing VAPID keys).")
    subs = subscriptions(store)
    if not subs:
        raise ValueError("No browser subscribed yet — enable the reminder in this browser first.")
    payload = {
        "title": "Starter reminder test",
        "body": "If you can see this, reminders will reach this browser.",
        "url": "/",
        "tag": "starter-test-push",
    }
    sent = failed = removed = 0
    for sub in subs:
        result = deliver(sub, payload, cfg)
        if result.get("ok"):
            sent += 1
        else:
            failed += 1
            log.warning("test push failed: %s", result.get("error") or result.get("status"))
            if result.get("remove"):
                store.delete("push_subscriptions", sub["id"])
                removed += 1
    return {"sent": sent, "failed": failed, "removed": removed}


# --------------------------------------------------------------------------- scheduler


def _local_now(now_utc: datetime, tz_name: str) -> datetime:
    try:
        tz = ZoneInfo(tz_name or DEFAULT_TIMEZONE)
    except (ZoneInfoNotFoundError, ValueError):
        tz = ZoneInfo(DEFAULT_TIMEZONE)
    return now_utc.astimezone(tz)


def _pending_items(store: Repo, today: str) -> list[dict[str, Any]]:
    """Reminder condition: open items that are due today or overdue."""
    return [r for r in store.list("items") if r.get("status") != "done" and r.get("dueDate") and str(r["dueDate"]) <= today]


def run_due_reminders(now_utc: datetime | None = None, repo: Repo | None = None) -> dict[str, int]:
    """Send reminders due at this instant. Safe to call repeatedly (once per user per local day)."""
    store = repo or default_repo
    stats = {"users": 0, "reminded": 0, "sent": 0, "failed": 0, "removed": 0}
    cfg = push_config()
    if not cfg["configured"]:
        return stats
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now = now.astimezone(timezone.utc)

    for user in store.list_global("users"):
        uid = str(user.get("id") or "")
        if not uid:
            continue
        with run_as(uid):
            prefs_rows = store.list("notification_prefs")
            prefs = prefs_rows[0] if prefs_rows else None
            if not prefs or not prefs.get("enabled"):
                continue
            stats["users"] += 1
            settings = store.list("settings")
            tz_name = str((settings[0].get("timezone") if settings else None) or DEFAULT_TIMEZONE)
            local_now = _local_now(now, tz_name)
            today = local_now.date().isoformat()
            if prefs.get("lastSentDate") == today:
                continue
            try:
                hh, mm = validate_time(str(prefs.get("time") or DEFAULT_TIME)).split(":")
                due_minutes = int(hh) * 60 + int(mm)
            except ValueError:
                due_minutes = 9 * 60
            if local_now.hour * 60 + local_now.minute < due_minutes:
                continue
            pending = _pending_items(store, today)
            if not pending:
                continue
            subs = subscriptions(store)
            if not subs:
                continue
            payload = reminder_payload(today, len(pending))
            sent = failed = removed = 0
            for sub in subs:
                result = deliver(sub, payload, cfg)
                if result.get("ok"):
                    sent += 1
                else:
                    failed += 1
                    log.warning("reminder push failed for user %s: %s", uid, result.get("error") or result.get("status"))
                    if result.get("remove"):
                        store.delete("push_subscriptions", sub["id"])
                        removed += 1
            stats["failed"] += failed
            stats["removed"] += removed
            if sent:
                stats["sent"] += sent
                stats["reminded"] += 1
                store.upsert_by(
                    "notification_prefs",
                    {},
                    {
                        **prefs,
                        "lastSentDate": today,
                        "lastSentAt": now.isoformat(timespec="seconds"),
                        "updatedAt": now.isoformat(timespec="seconds"),
                    },
                )
    return stats


async def reminder_loop(repo: Repo | None = None, interval: float | None = None) -> None:
    store = repo or default_repo
    wait = interval or interval_seconds()
    while True:
        try:
            await asyncio.to_thread(run_due_reminders, None, store)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("reminder loop failed")
        await asyncio.sleep(wait)
