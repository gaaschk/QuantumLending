"""Amortization math tests."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.origination import build_amortization, monthly_payment


def test_monthly_payment_known_value():
    # $20,000 at 5.5% APR over 60 months -> $382.02 (standard amortization)
    payment = monthly_payment(Decimal("20000"), Decimal("5.5"), 60)
    assert payment == Decimal("382.02")


def test_amortization_fully_amortizes():
    lines = build_amortization(
        Decimal("20000"), Decimal("5.5"), 60, date(2026, 1, 15)
    )
    assert len(lines) == 60
    assert lines[-1].balance == Decimal("0.00")
    # interest + principal == payment for every period
    for line in lines:
        assert line.principal + line.interest == line.payment
        assert line.interest > 0
        assert line.principal > 0


def test_amortization_interest_decreases():
    lines = build_amortization(
        Decimal("20000"), Decimal("5.5"), 60, date(2026, 1, 15)
    )
    interests = [line.interest for line in lines]
    assert interests[0] > interests[-1]
