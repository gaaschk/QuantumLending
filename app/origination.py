"""Origination service: approval action, loan creation, disbursement, amortization.

Produces a fully amortizing level-payment schedule. All money math is Decimal;
see ``app.json.MonetaryEncoder`` for wire serialization.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from app import audit, clock, events
from app.models import (
    AmortizationLine,
    Application,
    ApplicationStatus,
    Disbursement,
    DisbursementStatus,
    Loan,
    StoreIndex,
)

MONTHS_PER_YEAR = 12


def monthly_payment(principal: Decimal, annual_rate_percent: Decimal,
                    term_months: int) -> Decimal:
    """Constant monthly payment that fully amortizes over *term_months*."""
    if principal <= 0:
        return Decimal("0.00")
    r = Decimal(str(annual_rate_percent)) / Decimal("100") / Decimal(MONTHS_PER_YEAR)
    n = term_months
    if r == 0:
        return (principal / Decimal(n)).quantize(Decimal("0.01"))
    factor = (1 + r) ** n
    payment = principal * (r * factor) / (factor - 1)
    return payment.quantize(Decimal("0.01"))


def build_amortization(principal: Decimal, annual_rate_percent: Decimal,
                       term_months: int, start: date) -> list[AmortizationLine]:
    """Walk the loan to zero; the final payment self-corrects rounding."""
    r = Decimal(str(annual_rate_percent)) / Decimal("100") / Decimal(MONTHS_PER_YEAR)
    payment = monthly_payment(principal, annual_rate_percent, term_months)
    balance = principal
    lines: list[AmortizationLine] = []
    for period in range(1, term_months + 1):
        interest = (balance * r).quantize(Decimal("0.01"))
        pay = payment if period < term_months else (balance + interest).quantize(Decimal("0.01"))
        if pay > balance + interest:
            pay = (balance + interest).quantize(Decimal("0.01"))
        principal_part = (pay - interest).quantize(Decimal("0.01"))
        balance = (balance - principal_part).quantize(Decimal("0.01"))
        lines.append(
            AmortizationLine(
                period=period,
                date=start + timedelta(days=30 * period),
                payment=pay,
                principal=principal_part,
                interest=interest,
                balance=balance,
            )
        )
    return lines


def monthly_days(months: int) -> int:
    return 30 * months


class OriginationService:
    """Creates loans for approved applications and schedules disbursements."""

    def __init__(self, bus: events.EventBus, store: StoreIndex,
                 audit_log: audit.AuditLog) -> None:
        self.bus = bus
        self.store = store
        self.audit = audit_log

    def originate(self, application_id: str) -> Loan | None:
        app = self.store.find_application(application_id)
        if app is None:
            raise KeyError(f"application not found: {application_id}")
        # Idempotent: an already-originated application returns its existing loan.
        existing = next(
            (l for l in self.store.loans if l.application_id == application_id),
            None,
        )
        if existing is not None:
            return existing
        if app.decision != "approved" or app.rate_percent is None:
            raise ValueError(f"application {application_id} not approved")

        today = clock.today()
        payment = monthly_payment(app.amount, app.rate_percent, app.term_months)
        loan = Loan(
            application_id=app.id,
            borrower_id=app.borrower_id,
            amount=app.amount,
            rate_percent=app.rate_percent,
            term_months=app.term_months,
            disbursed_on=today,
            maturity_date=today + timedelta(days=monthly_days(app.term_months)),
            monthly_payment=payment,
            balance=app.amount,
            next_payment_date=today + timedelta(days=monthly_days(1)),
            amortization=build_amortization(
                app.amount, app.rate_percent, app.term_months, today
            ),
            disbursements=[
                Disbursement(date=today, amount=app.amount,
                             status=DisbursementStatus.scheduled)
            ],
        )
        self.store.add(loan)
        app.status = ApplicationStatus.originated
        self.audit.record(
            "origination", "loan.created", "loan", loan.id,
            {
                "amount": str(loan.amount),
                "rate_percent": str(loan.rate_percent),
                "payment": str(payment),
                "application_id": app.id,
            },
        )
        self.bus.publish(
            "loan.created",
            {"loan_id": loan.id, "application_id": app.id, "borrower_id": app.borrower_id},
        )
        return loan

    def disburse(self, loan_id: str) -> Loan:
        """Pay out any scheduled disbursements; returns the updated loan."""
        loan = self.store.find_loan(loan_id)
        if loan is None:
            raise KeyError(f"loan not found: {loan_id}")
        changed = False
        for d in loan.disbursements:
            if d.status == DisbursementStatus.scheduled:
                d.status = DisbursementStatus.paid
                d.paid_on = clock.today()
                changed = True
        if changed:
            self.audit.record(
                "origination", "loan.disbursed", "loan", loan.id,
                {"amount": str(loan.amount), "paid_on": str(loan.disbursements[0].paid_on)},
            )
            self.bus.publish("loan.disbursed", {"loan_id": loan.id})
        return loan
