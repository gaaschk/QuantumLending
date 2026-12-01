"""Notifications: simulated borrower communications (no real email sent)."""

from __future__ import annotations

from app import audit, clock, events
from app.models import Notification, NotificationKind, StoreIndex


class NotificationService:
    def __init__(self, bus: events.EventBus, store: StoreIndex,
                 audit_log: audit.AuditLog) -> None:
        self.bus = bus
        self.store = store
        self.audit = audit_log

    def send(self, borrower_id: str, kind: NotificationKind, subject: str,
             body: str, channel: str = "email") -> Notification:
        notification = Notification(
            borrower_id=borrower_id,
            kind=kind,
            channel=channel,
            subject=subject,
            body=body,
            sent_at=clock.today(),
        )
        self.store.add(notification)
        self.audit.record(
            "notifications", "notification.sent", "notification", notification.id,
            {"borrower_id": borrower_id, "kind": kind.value, "channel": channel},
        )
        return notification

    def list_for(self, borrower_id: str):
        return [n for n in self.store.notifications if n.borrower_id == borrower_id]
