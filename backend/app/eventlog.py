"""Best-effort event log for domain events on the bus.

Every `bus.publish(...)` is written to the `starter.events` logger (with request id and actor)
and appended to the tenant-scoped `events` collection. Persistence is intentionally best-effort:
a broken/unavailable event sink must never fail the business operation that published the fact.
Set `STARTER_EVENT_LOG=0` to keep logging but skip persistence.

Records are append-only audit facts, not an event-sourced state store: use cases still own state.
Delete-account / reset clean them up with the rest of the tenant's documents.
"""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Any

from .events import DomainEvent, EventBus, bus
from .repository import current_repo
from .request_context import current_request_id
from .tenancy import auth_mode

log = logging.getLogger("starter.events")

_SENSITIVE_KEY = re.compile(r"pass(word)?|secret|token|authorization|api[_-]?key|private[_-]?key", re.I)
_MAX_STR = 500
_MAX_ITEMS = 50


def persistence_enabled() -> bool:
    return os.environ.get("STARTER_EVENT_LOG", "1").strip().lower() not in ("0", "false", "no", "off")


def sanitize(value: Any, depth: int = 0) -> Any:
    """Keep event payloads safe to store/log: redact credential-like keys and bound sizes."""
    if depth > 4:
        return "…"
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in list(value.items())[:_MAX_ITEMS]:
            key = str(k)
            out[key] = "[redacted]" if _SENSITIVE_KEY.search(key) else sanitize(v, depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        return [sanitize(v, depth + 1) for v in list(value)[:_MAX_ITEMS]]
    if isinstance(value, str):
        return value[:_MAX_STR]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return str(value)[:_MAX_STR]


def persist_event(ev: DomainEvent) -> dict[str, Any]:
    """Insert the event into the current tenant's append-only `events` collection."""
    record = {
        "type": ev.name,
        "at": ev.at,
        "payload": sanitize(ev.payload),
        "requestId": current_request_id(),
        "actor": auth_mode(),
    }
    current_repo().insert("events", record)  # Repo stamps userId from the request tenant context
    return record


def _sink(ev: DomainEvent) -> None:
    payload = sanitize(ev.payload)
    log.info(
        "event=%s actor=%s rid=%s payload=%s",
        ev.name,
        auth_mode(),
        current_request_id() or "-",
        json.dumps(payload, default=str, sort_keys=True, separators=(",", ":")),
    )
    if not persistence_enabled():
        return
    try:
        persist_event(ev)
    except Exception:  # noqa: BLE001 — observability must not break the business operation
        log.exception("failed to persist domain event %s", ev.name)


_installed = False


def install_event_log(target: EventBus = bus) -> None:
    """Attach the logging/persistence sink once (called when the FastAPI app is created)."""
    global _installed
    if _installed:
        return
    target.subscribe("*", _sink)
    _installed = True


def is_installed() -> bool:
    return _installed
