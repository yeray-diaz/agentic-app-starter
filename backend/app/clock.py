"""Time, in the user's timezone.

Every "today / now / hour" in the backend goes through this clock so reminders, the agent's
sense of the day and stored dates agree — even when the server runs in another timezone.
The zone comes from the tenant's `settings.timezone` (default UTC). Tests can freeze it.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .config import DEFAULT_TIMEZONE
from .repository import Repo, current_repo


class Clock:
    def __init__(self) -> None:
        self._frozen: datetime | None = None

    # --- test helpers -------------------------------------------------------
    def freeze(self, at: datetime | None) -> None:
        """Freeze at an aware datetime (converted to UTC), or None to release."""
        self._frozen = at.astimezone(timezone.utc) if at is not None else None

    def reset(self) -> None:
        self._frozen = None

    # --- timezone -----------------------------------------------------------
    def tz_name(self, store: Repo | None = None) -> str:
        settings = (store or current_repo()).list("settings")
        return (settings[0].get("timezone") if settings else None) or DEFAULT_TIMEZONE

    def tz(self, store: Repo | None = None) -> ZoneInfo:
        try:
            return ZoneInfo(self.tz_name(store))
        except (ZoneInfoNotFoundError, ValueError):
            return ZoneInfo(DEFAULT_TIMEZONE)

    # --- time ----------------------------------------------------------------
    def now(self, store: Repo | None = None) -> datetime:
        """Current aware datetime in the user's timezone."""
        base = self._frozen or datetime.now(timezone.utc)
        return base.astimezone(self.tz(store))

    def today(self, store: Repo | None = None) -> date:
        return self.now(store).date()

    def iso_today(self, store: Repo | None = None) -> str:
        return self.today(store).isoformat()


clock = Clock()
