"""Servicing tests: payments, delinquency ladder, forbearance."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app import clock
from app.audit import AuditLog
from app.events import EventBus
from app.models import (
    DelinquencyBucket,
    Loan,
    LoanStatus,
    StoreIndex,
)
from app.servicing import ServicingService, bucket_for


def _make_service(loan):
    bus = EventBus()
    store = StoreIndex()
    audit_log = AuditLog()
    store.add(loan)
    return ServicingService(bus, store, audit_log), store


def _loan():
    return Loan(
        id="ln_1",
        application_id="app_x",
        borrower_id="brw_x",
        amount=Decimal("20000"),
        rate_percent=Decimal("5.50"),
        term_months=60,
        disbursed_on=date(2026, 1, 15),
        maturity_date=date(2028, 1, 14),
        monthly_payment=Decimal("382.02"),
        balance=Decimal("20000"),
        next_payment_date=date(2026, 2, 14),
    )


def test_bucket_for_thresholds():
    assert bucket_for(0) == DelinquencyBucket.current
    assert bucket_for(1) == DelinquencyBucket.grace
    assert bucket_for(15) == DelinquencyBucket.grace
    assert bucket_for(30) == DelinquencyBucket.d30
    assert bucket_for(59) == DelinquencyBucket.d30
    assert bucket_for(60) == DelinquencyBucket.d60
    assert bucket_for(90) == DelinquencyBucket.d90
    assert bucket_for(120) == DelinquencyBucket.default


def test_post_payment_splits_interest_first():
    svc, store = _make_service(_loan())
    clock.set_today(date(2026, 2, 14))
    payment = svc.post_payment("ln_1", Decimal("382.02"))
    loan = store.find_loan("ln_1")
    # one month of interest on 20000 at 5.5% / 12 = 91.67
    assert payment.interest == Decimal("91.67")
    assert payment.principal == Decimal("290.35")
    assert loan.balance == Decimal("19709.65")
    clock.set_today(None)


def test_missed_payment_and_escalation():
    svc, store = _make_service(_loan())
    svc.record_missed_payment("ln_1", on=date(2026, 2, 14))
    clock.set_today(date(2026, 4, 20))  # 65 days past due
    bucket = svc.update_delinquency("ln_1")
    assert bucket == DelinquencyBucket.d60
    clock.set_today(None)


def test_forbearance_pauses_and_resumes():
    svc, store = _make_service(_loan())
    svc.place_in_forbearance("ln_1", date(2026, 5, 14))
    loan = store.find_loan("ln_1")
    assert loan.status == LoanStatus.forbearance
    assert loan.forbearance_until == date(2026, 5, 14)
    svc.exit_forbearance("ln_1")
    assert loan.status == LoanStatus.active
    assert loan.forbearance_until is None
