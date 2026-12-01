"""Audit log completeness: every state change is recorded."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app import clock
from app.audit import AuditLog
from app.events import EventBus
from app.models import Application, Borrower, StoreIndex
from app.runtime import Runtime


def test_every_state_change_is_audited():
    clock.set_today(date(2026, 1, 15))
    try:
        rt = Runtime.build(data_dir="/tmp/los-audit-test")
        borrower = rt.intake.create_borrower(
            "A", "B", "a.b@example.com", date(2004, 1, 1), 700,
            Decimal("40000"),
        )
        app = rt.intake.submit_application(borrower.id, Decimal("10000"), 60)
        # the bus-driven flow decides + originates
        application = rt.store.find_application(app.id)
        loan = rt.store.loans[-1]
        rt.servicing.post_payment(loan.id, loan.monthly_payment,
                                  on=date(2026, 2, 15))
        rt.servicing.record_missed_payment(loan.id, on=date(2026, 3, 15))
        rt.servicing.update_delinquency(loan.id, as_of=date(2026, 4, 20))
        rt.servicing.place_in_forbearance(loan.id, date(2026, 5, 20))

        actions = [e.action for e in rt.audit_log.entries]
        for expected in [
            "borrower.created",
            "application.submitted",
            "application.approved",
            "loan.created",
            "document.generated",
            "notification.sent",
            "payment.posted",
            "payment.missed",
            "delinquency.escalated",
            "loan.forbearance",
        ]:
            assert expected in actions, f"missing audit action: {expected}"
    finally:
        clock.set_today(None)
