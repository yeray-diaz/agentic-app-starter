"""Owner/admin allowlist for the operator console (`/admin`, `/api/admin/*`).

Access requires a real account session whose verified email matches the allowlist.
Set `STARTER_ADMIN_EMAILS` (comma-separated) to enable the console; leave it unset or empty
to disable it entirely. There is deliberately no default admin account.
"""

from __future__ import annotations

import os

DEFAULT_ADMIN_EMAILS: tuple[str, ...] = ()


def admin_emails() -> set[str]:
    raw = os.environ.get("STARTER_ADMIN_EMAILS")
    if raw is None:
        return set(DEFAULT_ADMIN_EMAILS)
    return {part.strip().lower() for part in raw.split(",") if part.strip()}


def is_admin_email(email: str | None) -> bool:
    value = (email or "").strip().lower()
    return bool(value) and value in admin_emails()
