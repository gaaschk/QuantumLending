"""Application factory: build a fully wired LOS runtime.

One ``Runtime`` holds the store, bus, audit log, and all services. The FastAPI
app (``app.main``) and the CLI demo (``app.run_demo``) each build their own
runtime; the clock is set by the caller before use.
"""

from __future__ import annotations

from dataclasses import dataclass, field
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
    data_dir: Path

    @classmethod
    def build(cls, data_dir: Path | str = "data") -> "Runtime":
        data_dir = Path(data_dir)
        bus = EventBus()
        store = StoreIndex()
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
