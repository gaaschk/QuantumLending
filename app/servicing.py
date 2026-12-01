"""Servicing: payment posting, delinquency state machine, forbearance placeholder.

Delinquency buckets: current -> grace (1-15 days past due) -> d30 -> d60 -> d90
-> default. A payment arrives either on time (posted) or missed (the demo
simulates a missed payment explicitly); the bucket is computed from the number
of days past due.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from app import audit, clock, events
from app.models import (
    DelinquencyBucket,
    Loan,
    LoanStatus,
    Payment,
    PaymentStatus,
    StoreIndex,
)

# Ordered delinquency ladder; each rung is the *next* escalation step.
_LADDER = [
    DelinquencyBucket.current,
    DelinquencyBucket.grace,
    DelinquencyBucket.d30,
    DelinquencyBucket.d60,
    DelinquencyBucket.d90,
    DelinquencyBucket.default,
]

# Day thresholds mapping days-past-due -> bucket.
_THRESHOLDS = [
    (1, DelinquencyBucket.grace),
    (30, DelinquencyBucket.d30),
    (60, DelinquencyBucket.d60),
    (90, DelinquencyBucket.d90),
]


def bucket_for(days_past_due: int) -> DelinquencyBucket:
    if days_past_due < 1:
        return DelinquencyBucket.current
    bucket = DelinquencyBucket.current
    for threshold, b in _THRESHOLDS:
        if days_past_due >= threshold:
            bucket = b
        else:
            break
    if days_past_due >= 120:
        return DelinquencyBucket.default
    return bucket


def next_bucket(bucket: DelinquencyBucket) -> DelinquencyBucket:
    idx = _LADDER.index(bucket)
    return _LADDER[min(idx + 1, len(_LADDER) - 1)]


class ServicingService:
    def __init__(self, bus: events.EventBus, store: StoreIndex,
                 audit_log: audit.AuditLog) -> None:
        self.bus = bus
        self.store = store
        self.audit = audit_log

    # ------------------------------------------------------------------
    # Payments
    # ------------------------------------------------------------------

    def post_payment(self, loan_id: str, amount: Decimal,
                     on: "date | None" = None) -> Payment:
        """Post a real payment; splits interest first, remainder to principal."""
        loan = self._loan(loan_id)
        today = on or clock.today()
        interest = self.accrued_interest(loan)
        principal = amount - interest
        if principal < 0:  # payment too small to cover interest; treat as interest-only
            interest = amount
            principal = Decimal("0.00")
        loan.balance = (loan.balance - principal).quantize(Decimal("0.01"))
        if loan.balance <= 0:
            loan.balance = Decimal("0.00")
            loan.status = LoanStatus.paid
        payment = Payment(
            loan_id=loan.id,
            date=today,
            amount=amount,
            principal=principal,
            interest=interest,
            status=PaymentStatus.posted,
        )
        loan.payments.append(payment)
        loan.delinquency_bucket = DelinquencyBucket.current
        loan.delinquency_days = 0
        # Advance the due date by one 30-day month (MVP convention).
        if loan.status != LoanStatus.paid and loan.next_payment_date:
            loan.next_payment_date = loan.next_payment_date + timedelta(days=30)
        self.audit.record(
            "servicing", "payment.posted", "loan", loan.id,
            {"amount": str(amount), "principal": str(principal),
             "interest": str(interest), "balance": str(loan.balance)},
        )
        self.bus.publish("payment.posted",
                         {"loan_id": loan.id, "amount": str(amount)})
        return payment

    def record_missed_payment(self, loan_id: str, on: "date | None" = None) -> Payment:
        """Simulate a missed payment (synthetic only — no money moves)."""
        loan = self._loan(loan_id)
        today = on or clock.today()
        payment = Payment(
            loan_id=loan.id,
            date=today,
            amount=loan.monthly_payment,
            principal=Decimal("0.00"),
            interest=Decimal("0.00"),
            status=PaymentStatus.missed,
        )
        loan.payments.append(payment)
        self.audit.record(
            "servicing", "payment.missed", "loan", loan.id,
            {"expected": str(loan.monthly_payment)},
        )
        self.bus.publish("payment.missed", {"loan_id": loan.id})
        return payment

    def accrued_interest(self, loan: Loan) -> Decimal:
        """One month of simple interest on the outstanding balance."""
        monthly_rate = loan.rate_percent / Decimal("100") / Decimal("12")
        return (loan.balance * monthly_rate).quantize(Decimal("0.01"))

    # ------------------------------------------------------------------
    # Delinquency
    # ------------------------------------------------------------------

    def update_delinquency(self, loan_id: str,
                           as_of: "date | None" = None) -> DelinquencyBucket:
        """Escalate the delinquency bucket based on days past due."""
        loan = self._loan(loan_id)
        if loan.next_payment_date is None:
            return loan.delinquency_bucket
        as_of = as_of or clock.today()
        days_late = (as_of - loan.next_payment_date).days
        if days_late > 0 and loan.status == LoanStatus.active:
            loan.delinquency_days = days_late
            new_bucket = bucket_for(days_late)
            if new_bucket != loan.delinquency_bucket:
                loan.delinquency_bucket = new_bucket
                self.audit.record(
                    "servicing", "delinquency.escalated", "loan", loan.id,
                    {"bucket": new_bucket.value, "days_past_due": days_late},
                )
                self.bus.publish("delinquency.escalated",
                                 {"loan_id": loan.id, "bucket": new_bucket.value})
        return loan.delinquency_bucket

    # ------------------------------------------------------------------
    # Forbearance (placeholder)
    # ------------------------------------------------------------------

    def place_in_forbearance(self, loan_id: str, until: "date") -> Loan:
        """Placeholder: pause delinquency escalation until *until*."""
        loan = self._loan(loan_id)
        loan.status = LoanStatus.forbearance
        loan.forbearance_until = until
        self.audit.record(
            "servicing", "loan.forbearance", "loan", loan.id,
            {"until": until.isoformat()},
        )
        self.bus.publish("loan.forbearance", {"loan_id": loan.id, "until": until.isoformat()})
        return loan

    def exit_forbearance(self, loan_id: str) -> Loan:
        loan = self._loan(loan_id)
        if loan.status == LoanStatus.forbearance:
            loan.status = LoanStatus.active
            loan.forbearance_until = None
            self.audit.record(
                "servicing", "loan.forbearance_ended", "loan", loan.id, {},
            )
        return loan

    # ------------------------------------------------------------------

    def _loan(self, loan_id: str) -> Loan:
        loan = self.store.find_loan(loan_id)
        if loan is None:
            raise KeyError(f"loan not found: {loan_id}")
        return loan
