"""Pydantic models for the starter's collections and API contracts.

`Item` is a deliberately tiny example domain resource: it demonstrates the repository,
tenant scoping, use-case, router, agent-tool and UI patterns end to end. Replace it with your
own domain models — see docs/customization.md → "Replace the example domain".
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, field_validator


def _valid_timezone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError("Unknown timezone — use an IANA name like Europe/Madrid") from None
    return value


# ---------------------------------------------------------------- settings


class Settings(BaseModel):
    name: str = Field(default="", max_length=80)
    timezone: str = "UTC"

    @field_validator("timezone")
    @classmethod
    def _check_timezone(cls, value: str) -> str:
        return _valid_timezone(value)


class SettingsOut(Settings):
    id: Optional[str] = None
    stored: bool = False
    onboarded: bool = True


class OkResponse(BaseModel):
    ok: bool = True


# ---------------------------------------------------------------- example domain: items

ItemStatus = Literal["open", "done"]


class ItemIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    notes: str = Field(default="", max_length=4000)
    status: ItemStatus = "open"
    dueDate: Optional[str] = None  # YYYY-MM-DD
    priority: int = Field(default=2, ge=1, le=3)

    @field_validator("title")
    @classmethod
    def _strip_title(cls, value: str) -> str:
        cleaned = str(value or "").strip()
        if not cleaned:
            raise ValueError("title is required")
        return cleaned

    @field_validator("dueDate")
    @classmethod
    def _check_due_date(cls, value: Optional[str]) -> Optional[str]:
        if value in (None, ""):
            return None
        raw = str(value).strip()
        try:
            parsed = date.fromisoformat(raw)
        except ValueError:
            raise ValueError("dueDate must be a valid date in YYYY-MM-DD format") from None
        if raw != parsed.isoformat():
            raise ValueError("dueDate must be in YYYY-MM-DD format")
        return raw


class ItemUpdate(BaseModel):
    """Partial update; only provided fields are changed."""

    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    notes: Optional[str] = Field(default=None, max_length=4000)
    status: Optional[ItemStatus] = None
    dueDate: Optional[str] = None
    priority: Optional[int] = Field(default=None, ge=1, le=3)

    @field_validator("title")
    @classmethod
    def _strip_title(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = str(value).strip()
        if not cleaned:
            raise ValueError("title is required")
        return cleaned

    @field_validator("dueDate")
    @classmethod
    def _check_due_date(cls, value: Optional[str]) -> Optional[str]:
        if value in (None, ""):
            return None
        raw = str(value).strip()
        try:
            parsed = date.fromisoformat(raw)
        except ValueError:
            raise ValueError("dueDate must be a valid date in YYYY-MM-DD format") from None
        if raw != parsed.isoformat():
            raise ValueError("dueDate must be in YYYY-MM-DD format")
        return raw


class Item(ItemIn):
    id: str
    createdAt: Optional[str] = None
    updatedAt: Optional[str] = None
    completedAt: Optional[str] = None


# ---------------------------------------------------------------- events / audit


class EventOut(BaseModel):
    """A persisted domain event (append-only audit/history record)."""

    id: str
    type: str
    at: str
    payload: dict[str, Any] = Field(default_factory=dict)
    requestId: Optional[str] = None
    actor: Optional[str] = None


# ---------------------------------------------------------------- agent


class AgentChatOut(BaseModel):
    reply: str
    mode: str = "llm"


class AgentMessage(BaseModel):
    role: str
    text: str
    ts: Optional[str] = None
    id: Optional[str] = None


class AgentConversation(BaseModel):
    id: str
    title: str
    createdAt: Optional[str] = None
    updatedAt: Optional[str] = None
    closed: bool = False
    closedAt: Optional[str] = None
    messageCount: int = 0
    preview: str = ""


class AgentStatus(BaseModel):
    mode: str
    model: Optional[str] = None
    name: str = ""
    notes: int = 0


class AgentChip(BaseModel):
    label: str
    prompt: str


class AgentInsight(BaseModel):
    """Proactive, page-aware agent message for the dashboard rail."""

    surface: str
    surfaceLabel: str
    title: str
    message: str
    tone: str = "focus"
    chips: list[AgentChip] = Field(default_factory=list)
    generatedAt: str


class AgentSummary(BaseModel):
    """Structured JSON task example: a short workspace summary."""

    headline: str
    body: str
    highlights: list[str] = Field(default_factory=list)
    generatedAt: str


# ---------------------------------------------------------------- maintenance


class ResetOut(BaseModel):
    ok: bool
    removed: int
