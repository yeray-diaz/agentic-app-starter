"""Forward-only data migrations.

`meta` (collection) holds the schema version. On startup `run_migrations()`
applies any migration newer than the stored version, in order. Each migration
is idempotent and wrapped in a Unit of Work so a failure rolls the whole step
back and leaves the version untouched.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Callable

from .repository import Repo, current_repo

log = logging.getLogger("starter.migrations")

META_ID = "schema"


def current_version(store: Repo | None = None) -> int:
    repo = store or current_repo()
    row = repo.get("meta", META_ID)
    return int(row.get("version", 0)) if row else 0


def _set_version(repo: Repo, v: int) -> None:
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if repo.get("meta", META_ID):
        repo.update("meta", META_ID, {"version": v, "updatedAt": stamp})
    else:
        repo.insert("meta", {"id": META_ID, "version": v, "updatedAt": stamp})


# ---------------------------------------------------------------- migrations


def m1_backfill_user_id(repo: Repo) -> None:
    """Multi-user tenancy: legacy documents belong to the implicit local user."""
    from .db import COLLECTIONS
    from .tenancy import GLOBAL_COLLECTIONS, LOCAL_USER

    for name in COLLECTIONS:
        if name in GLOBAL_COLLECTIONS:
            continue
        for row in repo.list_global(name):
            if not row.get("userId"):
                repo.assign_owner(name, row["id"], LOCAL_USER)


MIGRATIONS: list[tuple[int, str, Callable[[Repo], None]]] = [
    (1, "tenancy-backfill-local-user", m1_backfill_user_id),
]


def run_migrations(store: Repo | None = None) -> int:
    """Apply pending migrations; returns the schema version afterwards."""
    repo = store or current_repo()
    version = current_version(repo)
    for v, name, fn in MIGRATIONS:
        if v <= version:
            continue
        with repo.transaction():
            fn(repo)
            _set_version(repo, v)
        log.info("migration applied: v%s %s", v, name)
        version = v
    return version
