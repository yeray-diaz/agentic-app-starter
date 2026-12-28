"""In-process domain events.

Use cases publish facts ("ItemCreated", "ItemCompleted", …) instead of calling each other for
side effects. Subscribers can react without the publisher knowing about them. Synchronous and
dependency-free on purpose.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable


@dataclass(frozen=True)
class DomainEvent:
    name: str
    payload: dict[str, Any] = field(default_factory=dict)
    at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="microseconds"))


class EventBus:
    def __init__(self) -> None:
        self._subs: dict[str, list[Callable[[DomainEvent], None]]] = defaultdict(list)
        self.history: list[DomainEvent] = []

    def subscribe(self, name: str, fn: Callable[[DomainEvent], None]) -> Callable[[], None]:
        self._subs[name].append(fn)

        def unsubscribe() -> None:
            if fn in self._subs[name]:
                self._subs[name].remove(fn)

        return unsubscribe

    def publish(self, name: str, **payload: Any) -> DomainEvent:
        ev = DomainEvent(name, payload)
        self.history.append(ev)
        del self.history[:-200]  # bounded ring
        for fn in list(self._subs.get(name, [])):
            fn(ev)
        for fn in list(self._subs.get("*", [])):
            fn(ev)
        return ev

    def clear(self) -> None:
        self.history.clear()


bus = EventBus()
