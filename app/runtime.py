"""Application factory: build a fully wired LOS runtime.

One ``Runtime`` holds the store, bus, audit log, and all services. The FastAPI
app (``app.main``) builds a runtime per request. The CLI demo
(``app.run_demo``) builds its own standalone runtime.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.audit import AuditLog
from app.documents import DocumentService
from app.events import EventBus
from app.intake import IntakeService
from app.models import StoreIndex
from app.notifications import NotificationService
from app.origination import OriginationService
from app.servicing import ServicingService
from app.underwriting import UnderwritingService
from app.wiring import wire_flow


@dataclass
class Runtime:
    bus: EventBus
    store: StoreIndex
    audit_log: AuditLog
    intake: IntakeService
    underwriting: UnderwritingService
    origination: OriginationService
    servicing: ServicingService
    documents: DocumentService
    notifications: NotificationService
    data_dir: Path | None

    @classmethod
    def build(
        cls, data_dir: Path | str = "data", *, store: StoreIndex | None = None,
        transactional: bool = False,
    ) -> "Runtime":
        data_dir = None if transactional else Path(data_dir)
        bus = EventBus(strict=transactional)
        store = store if store is not None else StoreIndex()
        audit_log = AuditLog()
        intake = IntakeService(bus, store, audit_log)
        underwriting = UnderwritingService(bus, store, audit_log)
        origination = OriginationService(bus, store, audit_log)
        servicing = ServicingService(bus, store, audit_log)
        documents = DocumentService(bus, store, audit_log, data_dir=data_dir)
        notifications = NotificationService(bus, store, audit_log)
        wire_flow(bus, store, audit_log, underwriting, origination,
                  documents, notifications)
        return cls(
            bus=bus,
            store=store,
            audit_log=audit_log,
            intake=intake,
            underwriting=underwriting,
            origination=origination,
            servicing=servicing,
            documents=documents,
            notifications=notifications,
            data_dir=data_dir,
        )
