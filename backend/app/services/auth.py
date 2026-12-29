"""Accounts, password hashing and session tokens.

- Passwords: PBKDF2-HMAC-SHA256, 210k iterations, per-user salt.
- Sessions: opaque random token returned once; only its SHA-256 hash is stored.
  Sliding 30-day expiry; logout deletes the session; password change rotates all sessions.
- Registration creates the account plus a default tenant-scoped `settings` row.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
from datetime import datetime, timedelta, timezone as tz
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pymongo.errors import DuplicateKeyError

from ..config import DEFAULT_TIMEZONE
from ..errors import Conflict, Forbidden, Unauthorized, ValidationError
from ..repository import Repo, new_id, repo as default_repo
from ..tenancy import LOCAL_USER, run_as

PBKDF2_ITERATIONS = 210_000
SESSION_DAYS = 30
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ---------------------------------------------------------------- helpers


def _now() -> datetime:
    return datetime.now(tz.utc)


def _iso(d: datetime | None = None) -> str:
    return (d or _now()).isoformat(timespec="seconds")


def _norm_email(email: str) -> str:
    return (email or "").strip().lower()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iters, salt_hex, hash_hex = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iters))
        return hmac.compare_digest(dk.hex(), hash_hex)
    except Exception:  # noqa: BLE001
        return False


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def public_user(user: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": user["id"],
        "email": user.get("email", ""),
        "name": user.get("name", ""),
        "hasPassword": bool(user.get("passwordHash")),
        "providers": sorted((user.get("oauth") or {}).keys()),
    }


def normalize_timezone(name: str, default: str = DEFAULT_TIMEZONE) -> str:
    """Validate an IANA timezone name (empty → default)."""
    tzname = (name or default).strip() or default
    try:
        ZoneInfo(tzname)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValidationError(f"Unknown timezone — use an IANA name like {default}") from None
    return tzname


_DUMMY_HASH: str | None = None


def _dummy_hash() -> str:
    """One PBKDF2 verify for unknown/social-only accounts keeps login timing uniform."""
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_password("starter-dummy-password")
    return _DUMMY_HASH


def max_users() -> int | None:
    raw = os.environ.get("STARTER_MAX_USERS", "").strip()
    if not raw:
        return None
    try:
        return max(0, int(raw))
    except ValueError:
        return None


def registration_open(repo: Repo = default_repo) -> bool:
    """Optional cap on total accounts (`STARTER_MAX_USERS`); unset = unlimited (rate-limited)."""
    cap = max_users()
    return cap is None or len(repo.list_global("users")) < cap


def ensure_registration_open(repo: Repo = default_repo) -> None:
    if not registration_open(repo=repo):
        raise Forbidden("Registration is closed on this server")


# ---------------------------------------------------------------- session cookie helpers


def session_cookie_name() -> str:
    return (os.environ.get("STARTER_SESSION_COOKIE") or "starter_session").strip() or "starter_session"


def cookie_secure(request: Any = None) -> bool:
    raw = os.environ.get("STARTER_COOKIE_SECURE")
    if raw is not None and raw.strip() != "":
        return raw.strip().lower() in ("1", "true", "yes", "on")
    if request is None:
        return False
    proto = str(request.headers.get("x-forwarded-proto", "")).split(",")[0].strip().lower()
    return proto == "https" or getattr(getattr(request, "url", None), "scheme", "") == "https"


def set_session_cookie(response: Any, request: Any, token: str) -> None:
    response.set_cookie(
        key=session_cookie_name(),
        value=token,
        max_age=SESSION_DAYS * 86400,
        httponly=True,
        secure=cookie_secure(request),
        samesite="lax",
        path="/",
    )


def clear_session_cookie(response: Any, request: Any) -> None:
    response.delete_cookie(
        key=session_cookie_name(),
        path="/",
        httponly=True,
        secure=cookie_secure(request),
        samesite="lax",
    )


def _validate_password(password: str) -> None:
    if not password or len(password) < 8:
        raise ValidationError("Password must be at least 8 characters long")
    if len(password) > 200:
        raise ValidationError("Password is too long")


def default_settings(name: str, timezone_name: str) -> dict[str, Any]:
    """The tenant-scoped settings row created with every new account."""
    return {"name": name, "timezone": timezone_name, "onboarded": False}


# ---------------------------------------------------------------- sessions


def create_session(user_id: str, repo: Repo = default_repo) -> str:
    token = secrets.token_urlsafe(32)
    now = _now()
    # Opportunistic cleanup of expired sessions (no background worker needed).
    for stale in repo.list_global("sessions"):
        if stale.get("expiresAt", "") <= _iso(now):
            repo.delete("sessions", stale["id"])
    repo.insert(
        "sessions",
        {
            "userId": user_id,
            "tokenHash": _hash_token(token),
            "createdAt": _iso(now),
            "lastUsedAt": _iso(now),
            "expiresAt": _iso(now + timedelta(days=SESSION_DAYS)),
        },
    )
    return token


def user_from_token(token: str, repo: Repo = default_repo) -> dict[str, Any] | None:
    """Resolve a bearer token to its user; slides the expiry. None if invalid/expired."""
    if not token:
        return None
    th = _hash_token(token)
    row = next((s for s in repo.list_global("sessions") if s.get("tokenHash") == th), None)
    if not row:
        return None
    try:
        expires = datetime.fromisoformat(row["expiresAt"])
    except (KeyError, ValueError):
        expires = _now() - timedelta(seconds=1)
    if expires <= _now():
        repo.delete("sessions", row["id"])
        return None
    user = repo.get("users", row.get("userId", ""))
    if not user:
        return None
    # slide expiry (max one write per hour to keep reads cheap)
    last = row.get("lastUsedAt", "")
    if not last or (datetime.fromisoformat(last) + timedelta(hours=1)) <= _now():
        repo.update("sessions", row["id"], {"lastUsedAt": _iso(), "expiresAt": _iso(_now() + timedelta(days=SESSION_DAYS))})
    return user


def logout(token: str, repo: Repo = default_repo) -> None:
    th = _hash_token(token or "")
    for s in repo.list_global("sessions"):
        if s.get("tokenHash") == th:
            repo.delete("sessions", s["id"])


# ---------------------------------------------------------------- accounts


def register(email: str, password: str, name: str = "", timezone_name: str = DEFAULT_TIMEZONE, repo: Repo = default_repo) -> dict[str, Any]:
    email = _norm_email(email)
    if not EMAIL_RE.match(email):
        raise ValidationError("Enter a valid email address")
    _validate_password(password)
    timezone_name = normalize_timezone(timezone_name)
    ensure_registration_open(repo=repo)
    if any(u.get("email") == email for u in repo.list_global("users")):
        raise Conflict("An account with this email already exists")
    display = (name or "").strip()[:80]
    try:
        user = repo.insert(
            "users",
            {
                "id": new_id(),
                "email": email,
                "name": display,
                "passwordHash": hash_password(password),
                "createdAt": _iso(),
            },
        )
    except DuplicateKeyError:
        # Two concurrent registrations for the same email: Mongo's unique index wins the race.
        raise Conflict("An account with this email already exists") from None
    with run_as(user["id"]):
        repo.insert("settings", default_settings(display, timezone_name))
    token = create_session(user["id"], repo=repo)
    return {"token": token, "user": public_user(user)}


def login(email: str, password: str, repo: Repo = default_repo) -> dict[str, Any]:
    email = _norm_email(email)
    user = next((u for u in repo.list_global("users") if u.get("email") == email), None)
    stored = (user.get("passwordHash") if user else "") or _dummy_hash()
    ok = verify_password(password, stored)
    if not user or not ok:
        raise Unauthorized("Invalid email or password")
    token = create_session(user["id"], repo=repo)
    return {"token": token, "user": public_user(user)}


def change_password(user_id: str, current_password: str, new_password: str, repo: Repo = default_repo) -> str:
    """Change the password, or set a first password on a social-only account."""
    user = repo.get("users", user_id)
    if not user:
        raise Unauthorized("Account not found")
    # Accounts created through Google/Apple have no password yet: let the signed-in
    # owner set one without a current password.
    if user.get("passwordHash") and not verify_password(current_password, user.get("passwordHash", "")):
        raise Unauthorized("Current password is incorrect")
    _validate_password(new_password)
    repo.update("users", user_id, {"passwordHash": hash_password(new_password), "updatedAt": _iso()})
    # invalidate every old session of this user, then issue a fresh token
    for s in repo.list_global("sessions"):
        if s.get("userId") == user_id:
            repo.delete("sessions", s["id"])
    return create_session(user_id, repo=repo)


def auth_required() -> bool:
    return os.environ.get("STARTER_REQUIRE_AUTH", "").strip().lower() in ("1", "true", "yes", "on")


def delete_account(user_id: str, password: str = "", repo: Repo = default_repo) -> None:
    """Delete the account and every document the user owns.

    Password accounts must confirm their password; social-only accounts have none
    to confirm (the authenticated session is the proof).
    """
    if user_id == LOCAL_USER:
        raise ValidationError("The local workspace can't be deleted")
    user = repo.get("users", user_id)
    if not user:
        raise Unauthorized("Account not found")
    if user.get("passwordHash") and not verify_password(password, user.get("passwordHash", "")):
        raise Unauthorized("Password is incorrect")
    from ..db import COLLECTIONS
    from ..tenancy import GLOBAL_COLLECTIONS

    with run_as(user_id):
        for name in COLLECTIONS:
            if name in GLOBAL_COLLECTIONS:
                continue
            for row in repo.list(name):
                repo.delete(name, row["id"])
    for s in repo.list_global("sessions"):
        if s.get("userId") == user_id:
            repo.delete("sessions", s["id"])
    # scaffold:analytics:start
    # First-party analytics events linked to the account are deleted with it; anonymous events stay.
    for event in repo.list_global("analytics_events"):
        if event.get("userId") == user_id:
            repo.delete("analytics_events", event["id"])
    # scaffold:analytics:end
    repo.delete("users", user_id)


class AuthUseCases:
    """Injectable account use cases (repository passed in by FastAPI DI)."""

    def __init__(self, repo: Repo) -> None:
        self.repo = repo

    def register(self, email: str, password: str, name: str = "", timezone_name: str = DEFAULT_TIMEZONE) -> dict[str, Any]:
        return register(email, password, name, timezone_name, repo=self.repo)

    def login(self, email: str, password: str) -> dict[str, Any]:
        return login(email, password, repo=self.repo)

    def logout(self, token: str) -> None:
        logout(token, repo=self.repo)

    def change_password(self, user_id: str, current_password: str, new_password: str) -> str:
        return change_password(user_id, current_password, new_password, repo=self.repo)

    def delete_account(self, user_id: str, password: str = "") -> None:
        delete_account(user_id, password, repo=self.repo)
