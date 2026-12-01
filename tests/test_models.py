"""Model serialization: money stays exact (Decimal -> string), never float."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.json import MonetaryEncoder
from app.models import Application, Borrower, Loan, StoreIndex
import json


def test_borrower_serializes_money_as_string():
    borrower = Borrower(annual_income=Decimal("45000.00"))
    payload = json.loads(json.dumps(borrower.model_dump(), cls=MonetaryEncoder))
    assert payload["annual_income"] == "45000.00"


def test_application_money_as_string_roundtrip():
    app = Application(
        borrower_id="brw_x", amount=Decimal("12345.67"), term_months=60,
        submitted_on=date(2026, 1, 15),
    )
    payload = json.loads(json.dumps(app.model_dump(), cls=MonetaryEncoder))
    assert payload["amount"] == "12345.67"
    assert isinstance(payload["amount"], str)


def test_store_index_roundtrip():
    store = StoreIndex()
    store.add(Borrower(id="brw_x", annual_income=Decimal("1.00")))
    store.add(Application(
        borrower_id="brw_x", amount=Decimal("5000.00"), term_months=24,
        submitted_on=date(2026, 1, 15),
    ))
    restored = StoreIndex.model_validate_json(store.model_dump_json())
    assert restored.borrowers[0].annual_income == Decimal("1.00")
    assert restored.applications[0].amount == Decimal("5000.00")
    assert restored.find_borrower("brw_x") is not None
    assert restored.find_application(restored.applications[0].id) is not None


def test_loan_amortization_serializes():
    loan = Loan(
        application_id="app_x", borrower_id="brw_x",
        amount=Decimal("1000"), rate_percent=Decimal("5.0"), term_months=12,
        disbursed_on=date(2026, 1, 15), maturity_date=date(2026, 12, 31),
        monthly_payment=Decimal("85.00"), balance=Decimal("1000"),
    )
    payload = json.loads(json.dumps(loan.model_dump(), cls=MonetaryEncoder))
    assert payload["amount"] == "1000"
    assert payload["balance"] == "1000"
