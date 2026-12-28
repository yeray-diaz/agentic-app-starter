"""Google Calendar (read-only) integration — generic third-party connection plumbing.

Users connect Google Calendar from Settings. OAuth refresh/access tokens are stored encrypted
at rest (see `services.crypto`), upcoming events from the primary calendar are fetched and
cached, and a compact event list is exposed in the agent workspace snapshot (`calendar`) so
the agent can reason about meetings and time constraints.

Read-only: we request `https://www.googleapis.com/auth/calendar.readonly` and never create,
edit or delete calendar events.

To reuse this pattern for another provider (e.g. Microsoft Graph): keep the `store_tokens` /
`sync_events` / `status` / `disconnect` / `calendar_context` surface, swap the HTTP helpers and
the provider's OAuth config.
"""

from __future__ import annotations

import logging
import os
import re
import time
from datetime import date, datetime, time as dt_time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from ..clock import clock
from ..config import DEFAULT_TIMEZONE
from ..repository import Repo, current_repo, repo as default_repo
from ..tenancy import run_as
from . import crypto

log = logging.getLogger("starter.gcal")

GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE = "https://oauth2.googleapis.com/revoke"
GOOGLE_CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.readonly"
EVENTS_URL = "https://www.googleapis.com/calendar/v3/calendars/{calendar_id}/events"
SYNC_MAX_AGE_SECONDS = 900
HTTP_TIMEOUT = 10.0


class CalendarError(Exception):
    """User-presentable calendar error."""


class CalendarAuthError(CalendarError):
    """Refresh token is invalid/revoked; the user must reconnect."""


def google_config() -> dict[str, str] | None:
    cid = os.environ.get("STARTER_GOOGLE_CLIENT_ID", "").strip()
    secret = os.environ.get("STARTER_GOOGLE_CLIENT_SECRET", "").strip()
    if not cid or not secret:
        return None
    return {"client_id": cid, "client_secret": secret}


def configured() -> bool:
    return google_config() is not None


# ---------------------------------------------------------------- token crypto


def _encrypt(value: str) -> str:
    try:
        return crypto.encrypt_token(value)
    except crypto.TokenCryptoUnavailable as exc:
        raise CalendarError("Google Calendar token encryption is not configured on this server.") from exc


def _decrypt(value: str) -> str:
    try:
        return crypto.decrypt_token(value)
    except crypto.TokenCryptoError as exc:
        raise CalendarAuthError("Google Calendar token could not be decrypted — reconnect Google Calendar.") from exc
    except crypto.TokenCryptoUnavailable as exc:
        raise CalendarError("Google Calendar token encryption is not configured on this server.") from exc


# ---------------------------------------------------------------- network helpers (monkeypatched in tests)


def _post_form(url: str, data: dict[str, str]) -> dict[str, Any]:
    try:
        r = httpx.post(url, data=data, headers={"Accept": "application/json"}, timeout=HTTP_TIMEOUT)
    except httpx.HTTPError as exc:
        raise CalendarError(f"Couldn't reach Google: {exc}") from exc
    if r.status_code >= 400:
        body = r.text[:300]
        log.warning("google calendar token endpoint returned %s: %s", r.status_code, body)
        if r.status_code in (400, 401) and "invalid_grant" in body:
            raise CalendarAuthError("Google Calendar access expired — reconnect Google Calendar.")
        raise CalendarError("Google rejected the calendar token request — try again.")
    return r.json()


def _fetch_raw_events(access_token: str, time_min: str, time_max: str) -> dict[str, Any]:
    try:
        r = httpx.get(
            EVENTS_URL.format(calendar_id="primary"),
            params={"timeMin": time_min, "timeMax": time_max, "singleEvents": "true", "orderBy": "startTime", "maxResults": "100"},
            headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
            timeout=HTTP_TIMEOUT,
        )
    except httpx.HTTPError as exc:
        raise CalendarError(f"Couldn't reach Google Calendar: {exc}") from exc
    if r.status_code == 401:
        raise CalendarAuthError("Google Calendar token expired — try again.")
    if r.status_code == 403:
        body = r.text[:1000]
        message = ""
        reason = ""
        try:
            payload = r.json()
            err = payload.get("error") if isinstance(payload, dict) else None
            if isinstance(err, dict):
                message = str(err.get("message") or "")
                errs = err.get("errors")
                if isinstance(errs, list) and errs and isinstance(errs[0], dict):
                    reason = str(errs[0].get("reason") or "")
        except Exception:  # noqa: BLE001
            pass
        low = message.lower()
        if "has not been used" in low or "disabled" in low or reason == "accessNotConfigured":
            log.warning("google calendar API is disabled for the OAuth project: %s", message[:240])
            url_match = re.search(r"https://console\.developers\.google\.com/\S+", message)
            enable_url = url_match.group(0).rstrip(".,)") if url_match else "https://console.cloud.google.com/apis/library/calendar-json.googleapis.com"
            raise CalendarError(
                "Google Calendar API is disabled in the Google Cloud project for this OAuth client. "
                f"Enable it at {enable_url} (wait a minute), then press Sync now — no need to reconnect."
            )
        if "insufficient" in low or reason in ("insufficientPermissions", "forbidden", "authError"):
            raise CalendarAuthError("Google Calendar permission was denied — disconnect and reconnect, allowing calendar access.")
        if reason in ("rateLimitExceeded", "userRateLimitExceeded", "quotaExceeded") or "quota" in low:
            raise CalendarError("Google Calendar rate limit reached — try again shortly.")
        log.warning("google calendar events endpoint returned 403: %s", body[:300])
        raise CalendarError("Google Calendar refused the request (403)" + (f": {message[:180]}" if message else " — check API access in Google Cloud Console."))
    if r.status_code >= 400:
        log.warning("google calendar events endpoint returned %s: %s", r.status_code, r.text[:300])
        raise CalendarError("Google Calendar returned an error — try again shortly.")
    return r.json()


def _revoke_token(token: str) -> None:
    try:
        httpx.post(GOOGLE_REVOKE, data={"token": token}, timeout=5.0)
    except httpx.HTTPError:
        pass


# ---------------------------------------------------------------- storage


def _row(store: Repo) -> dict[str, Any] | None:
    rows = store.list("calendar_accounts")
    return rows[0] if rows else None


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _tz_for(store: Repo) -> ZoneInfo:
    settings = store.list("settings")
    name = str((settings[0].get("timezone") if settings else None) or DEFAULT_TIMEZONE)
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo(DEFAULT_TIMEZONE)


def _normalize_events(items: list[dict[str, Any]], tz: ZoneInfo) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in items or []:
        if not isinstance(item, dict) or item.get("status") == "cancelled":
            continue
        start = item.get("start") if isinstance(item.get("start"), dict) else {}
        end = item.get("end") if isinstance(item.get("end"), dict) else {}
        title = str(item.get("summary") or item.get("title") or "").strip()[:160] or "(No title)"
        if start.get("date"):
            date_str = str(start["date"])[:10]
            try:
                date.fromisoformat(date_str)
            except ValueError:
                continue
            out.append({"id": str(item.get("id") or ""), "title": title, "date": date_str, "start": "", "end": "", "allDay": True})
            continue
        start_raw = start.get("dateTime")
        end_raw = end.get("dateTime")
        if not start_raw:
            continue
        try:
            st = datetime.fromisoformat(str(start_raw).replace("Z", "+00:00"))
            en = datetime.fromisoformat(str(end_raw).replace("Z", "+00:00")) if end_raw else st
        except ValueError:
            continue
        if st.tzinfo is None:
            st = st.replace(tzinfo=timezone.utc)
        if en.tzinfo is None:
            en = en.replace(tzinfo=timezone.utc)
        st_local = st.astimezone(tz)
        en_local = en.astimezone(tz)
        out.append(
            {
                "id": str(item.get("id") or ""),
                "title": title,
                "date": st_local.date().isoformat(),
                "start": st_local.strftime("%H:%M"),
                "end": en_local.strftime("%H:%M"),
                "allDay": False,
            }
        )
    out.sort(key=lambda e: (e["date"], "0" if e["allDay"] else "1", e.get("start") or "", e.get("title") or ""))
    return out[:80]


def _access_token(store: Repo, row: dict[str, Any]) -> str:
    now = time.time()
    access = row.get("accessTokenEnc")
    if access and float(row.get("tokenExpiresAt") or 0) > now + 60:
        return _decrypt(str(access))
    refresh_enc = row.get("refreshTokenEnc")
    if not refresh_enc:
        raise CalendarAuthError("Google Calendar is not connected — connect it in Settings.")
    cfg = google_config()
    if not cfg:
        raise CalendarError("Google Calendar isn't configured on this server.")
    tokens = _post_form(
        GOOGLE_TOKEN,
        {
            "client_id": cfg["client_id"],
            "client_secret": cfg["client_secret"],
            "refresh_token": _decrypt(str(refresh_enc)),
            "grant_type": "refresh_token",
        },
    )
    new_access = str(tokens.get("access_token") or "")
    if not new_access:
        raise CalendarError("Google didn't return a calendar access token — try reconnecting.")
    patch: dict[str, Any] = {
        "accessTokenEnc": _encrypt(new_access),
        "tokenExpiresAt": now + float(tokens.get("expires_in") or 3600),
        "updatedAt": _iso_now(),
    }
    if tokens.get("refresh_token"):
        patch["refreshTokenEnc"] = _encrypt(str(tokens["refresh_token"]))
    store.update("calendar_accounts", row["id"], patch)
    return new_access


def store_tokens(user_id: str, tokens: dict[str, Any], repo: Repo | None = None) -> dict[str, Any]:
    """Save OAuth tokens for a user (encrypted) and try an initial event sync."""
    store = repo or default_repo
    cfg = google_config()
    if not cfg:
        raise CalendarError("Google Calendar isn't configured on this server.")
    access = str(tokens.get("access_token") or "")
    if not access:
        raise CalendarError("Google didn't return an access token — try again.")
    with run_as(user_id):
        existing = _row(store) or {}
        refresh = str(tokens.get("refresh_token") or "")
        if not refresh and existing.get("refreshTokenEnc"):
            try:
                refresh = _decrypt(str(existing["refreshTokenEnc"]))
            except CalendarError:
                refresh = ""
        if not refresh:
            raise CalendarError("Google didn't return a refresh token — remove Starter from your Google account permissions and connect again.")
        doc = {
            "provider": "google",
            "calendarId": "primary",
            "refreshTokenEnc": _encrypt(refresh),
            "accessTokenEnc": _encrypt(access),
            "tokenExpiresAt": time.time() + float(tokens.get("expires_in") or 3600),
            "scope": str(tokens.get("scope") or GOOGLE_CALENDAR_SCOPE)[:500],
            "events": existing.get("events") or [],
            "eventsFetchedAt": existing.get("eventsFetchedAt"),
            "connectedAt": existing.get("connectedAt") or _iso_now(),
            "updatedAt": _iso_now(),
            "syncError": "",
        }
        row = store.upsert_by("calendar_accounts", {}, doc)
        try:
            row = sync_events(store)
        except Exception as exc:  # noqa: BLE001 — connection stays valid; UI shows sync error
            log.warning("initial Google Calendar sync failed: %s", exc)
            store.update("calendar_accounts", row["id"], {"syncError": str(exc)[:240], "updatedAt": _iso_now()})
            row = _row(store) or row
        return row


def sync_events(store: Repo | None = None) -> dict[str, Any]:
    """Fetch the next 7 days of primary-calendar events and cache normalized entries."""
    store = store or current_repo()
    row = _row(store)
    if not row or not row.get("refreshTokenEnc"):
        raise CalendarError("Connect Google Calendar first.")
    tz = _tz_for(store)
    now_local = clock.now(store).astimezone(tz)
    start_local = datetime.combine(now_local.date(), dt_time.min, tzinfo=tz)
    end_local = start_local + timedelta(days=7)
    time_min = start_local.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    time_max = end_local.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    try:
        token = _access_token(store, row)
        raw = _fetch_raw_events(token, time_min, time_max)
    except CalendarAuthError:
        # Refresh token revoked/expired: drop the connection so the UI asks to reconnect.
        store.delete("calendar_accounts", row["id"])
        raise
    except CalendarError as exc:
        store.update("calendar_accounts", row["id"], {"syncError": str(exc)[:240], "updatedAt": _iso_now()})
        raise
    events = _normalize_events(raw.get("items") or [], tz)
    store.update(
        "calendar_accounts",
        row["id"],
        {"events": events, "eventsFetchedAt": _iso_now(), "updatedAt": _iso_now(), "syncError": ""},
    )
    return _row(store) or row


def refresh_if_stale(store: Repo | None = None, *, max_age: int = SYNC_MAX_AGE_SECONDS) -> dict[str, Any] | None:
    """Best-effort sync used by status/agent context; never raises."""
    store = store or current_repo()
    row = _row(store)
    if not row or not row.get("refreshTokenEnc"):
        return None
    fetched = row.get("eventsFetchedAt")
    fresh = False
    if fetched:
        try:
            then = datetime.fromisoformat(str(fetched).replace("Z", "+00:00"))
            if then.tzinfo is None:
                then = then.replace(tzinfo=timezone.utc)
            fresh = (datetime.now(timezone.utc) - then).total_seconds() <= max_age
        except ValueError:
            fresh = False
    if fresh:
        return row
    try:
        return sync_events(store)
    except CalendarError as exc:
        log.info("Google Calendar background sync skipped: %s", exc)
        return _row(store)


def status(store: Repo | None = None, *, auto_sync: bool = True) -> dict[str, Any]:
    store = store or current_repo()
    if auto_sync:
        refresh_if_stale(store)
    row = _row(store)
    connected = bool(row and row.get("refreshTokenEnc"))
    events = list(row.get("events") or []) if connected else []
    # Show the next few days only (events are already fetched for the next 7 days).
    tz = _tz_for(store)
    today = clock.now(store).astimezone(tz).date()
    horizon = (today + timedelta(days=3)).isoformat()
    events = [e for e in events if str(e.get("date") or "") >= today.isoformat() and str(e.get("date") or "") <= horizon]
    return {
        "provider": "google",
        "configured": configured(),
        "connected": connected,
        "lastSyncedAt": row.get("eventsFetchedAt") if row else None,
        "events": events[:30],
        "syncError": str(row.get("syncError") or "") if row else "",
    }


def disconnect(store: Repo | None = None) -> dict[str, Any]:
    store = store or current_repo()
    row = _row(store)
    if row:
        if row.get("refreshTokenEnc"):
            try:
                _revoke_token(_decrypt(str(row["refreshTokenEnc"])))
            except CalendarError:
                pass
        store.delete("calendar_accounts", row["id"])
    return status(store, auto_sync=False)


def calendar_context(now: datetime, store: Repo | None = None) -> dict[str, Any]:
    """Compact calendar slice for the agent snapshot (today through +2 days)."""
    store = store or current_repo()
    row = _row(store)
    if not row or not row.get("refreshTokenEnc"):
        return {"connected": False, "provider": "google", "events": []}
    tz = _tz_for(store)
    today = now.astimezone(tz).date()
    end = (today + timedelta(days=2)).isoformat()
    events = [
        e
        for e in (row.get("events") or [])
        if str(e.get("date") or "") >= today.isoformat() and str(e.get("date") or "") <= end
    ]
    return {
        "connected": True,
        "provider": "google",
        "lastSyncedAt": row.get("eventsFetchedAt"),
        "events": events[:30],
    }
