"""Tests for the UI-facing list and clock endpoints."""

from __future__ import annotations

from datetime import date

from fastapi.testclient import TestClient

from app import clock


def _make_application(client: TestClient) -> tuple[str, str]:
    """Create a borrower + application; returns (borrower_id, application_id)."""
    r = client.post(
        "/api/v1/intake/borrowers",
        json={
            "first_name": "Ada",
            "last_name": "Lovelace",
            "email": "ada@example.com",
            "dob": "2002-03-01",
            "credit_score": 740,
            "annual_income": "65000.00",
        },
    )
    assert r.status_code == 200, r.text
    borrower_id = r.json()["id"]
    r = client.post(
        "/api/v1/intake/applications",
        json={"borrower_id": borrower_id, "amount": "30000.00",
              "term_months": 120},
    )
    assert r.status_code == 200, r.text
    return borrower_id, r.json()["id"]


def test_list_borrowers_endpoint(lending_client):
    clock.set_today(date(2026, 2, 1))
    try:
        client = lending_client
        r = client.get("/api/v1/intake/borrowers")
        assert r.status_code == 200
        before = r.json()

        borrower_id, _ = _make_application(client)
        r = client.get("/api/v1/intake/borrowers")
        assert r.status_code == 200
        body = r.json()
        assert len(body) == len(before) + 1
        created = next(b for b in body if b["id"] == borrower_id)
        assert created["first_name"] == "Ada"
        assert created["last_name"] == "Lovelace"
        assert created["email"] == "ada@example.com"
        assert created["credit_score"] == 740
    finally:
        clock.set_today(None)


def test_list_loans_endpoint(lending_client):
    clock.set_today(date(2026, 2, 1))
    try:
        client = lending_client
        _make_application(client)  # auto-originates

        r = client.get("/api/v1/servicing/loans")
        assert r.status_code == 200
        body = r.json()
        assert len(body) >= 1
        loan = body[-1]
        assert loan["borrower_name"] == "Ada Lovelace"
        assert loan["status"] == "active"
        assert loan["delinquency_bucket"] == "current"
        assert loan["balance"] == "30000.00"
        assert loan["amount"] == "30000.00"
        assert loan["monthly_payment"]
        for key in ("id", "borrower_id", "rate_percent", "term_months",
                    "next_payment_date"):
            assert key in loan
    finally:
        clock.set_today(None)


def test_clock_get_and_advance(lending_client):
    clock.set_today(date(2026, 3, 10))
    try:
        client = lending_client
        r = client.get("/api/v1/clock")
        assert r.status_code == 200
        assert r.json()["today"] == "2026-03-10"

        r = client.post("/api/v1/clock/advance", json={"days": 3})
        assert r.status_code == 200
        assert r.json()["today"] == "2026-03-13"
        assert r.json()["days"] == 3

        r = client.post("/api/v1/clock/advance", json={"days": -1})
        assert r.status_code == 200
        assert r.json()["today"] == "2026-03-12"
    finally:
        clock.set_today(None)


def test_clock_advance_reconciles_delinquency(lending_client):
    """Advancing the clock past a due date escalates a missed-payment loan."""
    clock.set_today(date(2026, 1, 15))
    try:
        client = lending_client
        _, application_id = _make_application(client)
        loan_id = _find_loan_id(application_id)

        r = client.post("/api/v1/servicing/payments/missed",
                        json={"loan_id": loan_id})
        assert r.status_code == 200
        # skip the due date by > 30 days
        r = client.post("/api/v1/clock/advance", json={"days": 45})
        assert r.status_code == 200
        r = client.get(f"/api/v1/servicing/loans/{loan_id}")
        assert r.json()["delinquency_bucket"] in ("grace", "d30")
        assert r.json()["delinquency_days"] >= 14
    finally:
        clock.set_today(None)


def _find_loan_id(application_id: str) -> str:
    from app import main as main_module

    for loan in main_module._store.loans:
        if loan.application_id == application_id:
            return loan.id
    raise AssertionError(f"no loan for application {application_id}")
