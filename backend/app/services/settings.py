"""Profile/settings use cases — injectable via `SettingsUseCases`."""

from __future__ import annotations

from typing import Any

from ..models import Settings
from ..repository import Repo

_DEFAULT = Settings(name="", timezone="UTC")


class SettingsUseCases:
    def __init__(self, repo: Repo) -> None:
        self.repo = repo

    def get(self) -> dict[str, Any]:
        rows = self.repo.list("settings")
        if rows:
            # `onboarded` is explicit: accounts are created with a settings row up-front
            # (so name/timezone survive) but still go through onboarding on first visit.
            return {**rows[0], "stored": True, "onboarded": bool(rows[0].get("onboarded", True))}
        return {**_DEFAULT.model_dump(), "stored": False, "onboarded": False}

    def save(self, body: Settings) -> dict[str, Any]:
        rows = self.repo.list("settings")
        data = {**body.model_dump(), "onboarded": True}  # saving settings = onboarding done
        if rows:
            row = self.repo.update("settings", rows[0]["id"], data) or {**data, "id": rows[0]["id"]}
        else:
            row = self.repo.insert("settings", data)
        return {**row, "stored": True, "onboarded": True}
