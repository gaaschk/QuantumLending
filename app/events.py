"""Small in-process pub/sub event bus.

Services never call each other directly: they raise domain events and the
router (see :mod:`app.wiring`) subscribes handlers, which keeps the bounded
contexts decoupled — the same shape that later becomes real queue consumers.
Handlers run synchronously in subscription order. Transactional runtimes
propagate listener failures so a partially applied flow can roll back.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, DefaultDict

log = logging.getLogger("los.bus")

Handler = Callable[["Event"], None]


@dataclass
class Event:
    type: str
    payload: dict[str, Any] = field(default_factory=dict)

    def __repr__(self) -> str:  # pragma: no cover - display helper
        return f"Event({self.type}, {self.payload})"


class EventBus:
    def __init__(self, *, strict: bool = False) -> None:
        self.strict = strict
        self._subs: DefaultDict[str, list[Handler]] = defaultdict(list)

    def subscribe(self, event_type: str, handler: Handler) -> None:
        self._subs[event_type].append(handler)

    def publish(self, event_type: str, payload: dict[str, Any] | None = None) -> None:
        event = Event(event_type, payload or {})
        for handler in list(self._subs.get(event_type, [])):
            try:
                handler(event)
            except Exception:  # noqa: BLE001 - keep the flow alive per listener
                if self.strict:
                    raise
                log.exception("handler failed for event %s", event_type)

    def reset(self) -> None:
        self._subs.clear()
