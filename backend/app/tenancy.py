"""Per-request tenant context.

FastAPI principal dependencies (`app.dependencies.require_principal` / `optional_principal`)
resolve the caller and set `current_user_id` for the duration of the request. The repository
scopes every user-owned collection by it, so use cases and services never handle user ids
themselves.

Collections in GLOBAL_COLLECTIONS are not tenant-scoped (auth, sessions, OAuth state, meta,
platform analytics). Default user is "local" — the implicit local-first user when auth isn't
required.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator

GLOBAL_COLLECTIONS: set[str] = {
    "users",
    "sessions",
    "meta",
    "oauth_states",  # scaffold:oauth
    "analytics_events",  # scaffold:analytics
}
LOCAL_USER = "local"

_user_id: ContextVar[str] = ContextVar("starter_user_id", default=LOCAL_USER)
_auth_mode: ContextVar[str] = ContextVar("starter_auth_mode", default="local")


def current_user_id() -> str:
    return _user_id.get()


def set_user_id(uid: str) -> object:
    return _user_id.set(uid)


def reset_user_id(token: object) -> None:
    _user_id.reset(token)  # type: ignore[arg-type]


def auth_mode() -> str:
    return _auth_mode.get()


def set_auth_mode(mode: str) -> object:
    return _auth_mode.set(mode)


def reset_auth_mode(token: object) -> None:
    _auth_mode.reset(token)  # type: ignore[arg-type]


@contextmanager
def run_as(user_id: str) -> Iterator[None]:
    """Temporarily execute code as another user (registration, background jobs, deletion…)."""
    token = _user_id.set(user_id)
    try:
        yield
    finally:
        _user_id.reset(token)


def is_scoped(collection: str) -> bool:
    return collection not in GLOBAL_COLLECTIONS
