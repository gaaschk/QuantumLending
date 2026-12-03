"""Audit log: an append-only record of every state change and domain event.

Every service writes here through :func:`record`. The web runtime persists entries in the same PostgreSQL transaction as the change.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app import clock

log = logging.getLogger("los.audit")


@dataclass
class AuditEntry:
    ts: date
    actor: str  # domain that caused the change, e.g. "underwriting"
    action: str  # e.g. "status_change" / "payment.posted"
    subject_type: str  # "application" | "loan" | ...
    subject_id: str
    detail: dict[str, Any] = field(default_factory=dict)


class AuditLog:
    def __init__(self) -> None:
        self.entries: list[AuditEntry] = []
        self._seen: set[tuple[str, str, str]] = set()  # (subject_type, id, action)

    def record(
        self,
        actor: str,
        action: str,
        subject_type: str,
        subject_id: str,
        detail: dict[str, Any] | None = None,
    ) -> AuditEntry:
        entry = AuditEntry(
            ts=clock.today(),
            actor=actor,
            action=action,
            subject_type=subject_type,
            subject_id=subject_id,
            detail=dict(detail or {}),
        )
        self.restore(entry)
        log.info("audit: %s %s %s %s", actor, action, subject_type, subject_id)
        return entry

    def restore(self, entry: AuditEntry) -> None:
        self.entries.append(entry)
        self._seen.add((entry.subject_type, entry.subject_id, entry.action))

    def has(self, subject_type: str, subject_id: str, action: str) -> bool:
        return (subject_type, subject_id, action) in self._seen
