"""Underwriting service: deterministic synthetic scoring and rules.

Decisions are a pure function of the (synthetic) borrower's credit score,
requested amount, and term. No real credit data is consulted.
"""

from __future__ import annotations

from decimal import Decimal

from app import audit, clock, events
from app.models import Application, ApplicationStatus, StoreIndex

# Score bands -> (risk band, annual rate %). Anything below the floor declines.
_BANDS = [
    (720, "super-prime", Decimal("5.50")),
    (650, "prime", Decimal("6.50")),
    (600, "near-prime", Decimal("8.50")),
]
_MAX_AMOUNT = Decimal("100000.00")
_MAX_TERM = 180
_CREDIT_FLOOR = 600


class UnderwritingService:
    def __init__(self, bus: events.EventBus, store: StoreIndex,
                 audit_log: audit.AuditLog) -> None:
        self.bus = bus
        self.store = store
        self.audit = audit_log

    def decide(self, application_id: str) -> Application:
        app = self.store.find_application(application_id)
        if app is None:
            raise KeyError(f"application not found: {application_id}")
        app.status = ApplicationStatus.underwriting
        self.audit.record(
            "underwriting", "application.underwriting", "application", app.id,
            {},
        )
        borrower = self.store.find_borrower(app.borrower_id)
        score = borrower.credit_score if borrower else 0
        reason: str | None = None

        if app.amount > _MAX_AMOUNT or app.term_months > _MAX_TERM:
            success = False
            reason = (
                f"amount {app.amount} exceeds {_MAX_AMOUNT} or "
                f"term {app.term_months} exceeds {_MAX_TERM} months"
            )
        elif score < _CREDIT_FLOOR:
            success = False
            reason = f"credit score {score} below floor {_CREDIT_FLOOR}"
        else:
            band, rate = next(
                (b[1], b[2]) for b in _BANDS if score >= b[0]
            )
            app.risk_band = band
            app.rate_percent = rate
            success = True
            reason = "synthetic rules satisfied"

        app.decision = "approved" if success else "declined"
        app.reason = reason
        if success:
            app.status = ApplicationStatus.approved
            self.audit.record(
                "underwriting", "application.approved", "application", app.id,
                {"band": app.risk_band, "rate_percent": str(app.rate_percent)},
            )
        else:
            app.status = ApplicationStatus.declined
            self.audit.record(
                "underwriting", "application.declined", "application", app.id,
                {"reason": reason},
            )

        self.bus.publish(
            "application.decision",
            {"application_id": app.id, "approved": success},
        )
        return app
