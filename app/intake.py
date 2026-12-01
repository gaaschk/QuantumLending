"""Intake: borrowers and applications.

Bounded context for capturing a synthetic borrower and their loan request.
Raises ``application.submitted``; the router reacts by submitting the
application to underwriting.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from app import audit, clock, events
from app.models import Application, Borrower, StoreIndex


class IntakeService:
    def __init__(self, bus: events.EventBus, store: StoreIndex,
                 audit_log: audit.AuditLog) -> None:
        self.bus = bus
        self.store = store
        self.audit = audit_log

    def create_borrower(
        self,
        first_name: str,
        last_name: str,
        email: str,
        dob: date,
        credit_score: int,
        annual_income: Decimal,
    ) -> Borrower:
        borrower = Borrower(
            first_name=first_name,
            last_name=last_name,
            email=email,
            dob=dob,
            credit_score=credit_score,
            annual_income=annual_income,
        )
        self.store.add(borrower)
        self.audit.record(
            "intake", "borrower.created", "borrower", borrower.id,
            {"email": borrower.email},
        )
        return borrower

    def submit_application(
        self,
        borrower_id: str,
        amount: Decimal,
        term_months: int = 120,
    ) -> Application:
        borrower = self.store.find_borrower(borrower_id)
        if borrower is None:
            raise KeyError(f"borrower not found: {borrower_id}")
        application = Application(
            borrower_id=borrower_id,
            amount=amount,
            term_months=term_months,
            submitted_on=clock.today(),
        )
        self.store.add(application)
        self.audit.record(
            "intake", "application.submitted", "application", application.id,
            {"amount": str(amount), "term_months": term_months},
        )
        self.bus.publish("application.submitted", {"application_id": application.id})
        return application

    def list_applications(self, borrower_id: Optional[str] = None):
        apps = self.store.applications
        if borrower_id:
            apps = [a for a in apps if a.borrower_id == borrower_id]
        return apps
