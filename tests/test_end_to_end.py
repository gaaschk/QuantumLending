"""End-to-end flow test through the FastAPI TestClient."""

from __future__ import annotations

from datetime import date

from fastapi.testclient import TestClient

from app import clock
from app.main import app


def test_full_flow_via_api():
    clock.set_today(date(2026, 1, 15))
    client = TestClient(app)
    try:
        # 1. create borrower
        r = client.post(
            "/api/v1/intake/borrowers",
            json={
                "first_name": "Test",
                "last_name": "Borrower",
                "email": "test@example.com",
                "dob": "2004-06-15",
                "credit_score": 730,
                "annual_income": "50000.00",
            },
        )
        assert r.status_code == 200, r.text
        borrower_id = r.json()["id"]

        # 2. submit application
        r = client.post(
            "/api/v1/intake/applications",
            json={"borrower_id": borrower_id, "amount": "20000.00",
                  "term_months": 60},
        )
        assert r.status_code == 200, r.text
        application_id = r.json()["id"]
        # The event-driven flow runs synchronously: by the time this response
        # returns, underwriting + origination have already processed the app.
        assert r.json()["status"] == "originated"

        # 3. auto flow: underwriting + origination + docs + notifications
        r = client.get("/api/v1/intake/applications")
        apps = r.json()
        target = next(a for a in apps if a["id"] == application_id)
        assert target["decision"] == "approved"
        assert target["status"] == "originated"

        # 4. loan exists with a scheduled disbursement
        r = client.get("/api/v1/servicing/loans")
        assert r.status_code == 200
        loan = next(l for l in r.json() if l["application_id"] == application_id)
        loan_id = loan["id"]
        r = client.get(f"/api/v1/servicing/loans/{loan_id}")
        assert r.status_code == 200
        assert r.json()["disbursements"][0]["status"] == "scheduled"

        # 5. disburse the loan
        r = client.post("/api/v1/origination/disburse",
                        json={"loan_id": loan_id})
        assert r.status_code == 200, r.text
        assert r.json()["disbursements"][0]["status"] == "paid"
        r = client.get(f"/api/v1/notifications?borrower_id={borrower_id}")
        kinds = [n["kind"] for n in r.json()]
        assert "disbursement" in kinds

        # 6. audit trail includes the key steps
        r = client.get("/api/v1/audit")
        assert r.status_code == 200
        actions = [e["action"] for e in r.json()]
        assert "application.approved" in actions
        assert "loan.created" in actions
        assert "loan.disbursed" in actions
        assert "document.generated" in actions
        assert "notification.sent" in actions

        # 7. documents exist
        r = client.get("/api/v1/documents")
        assert r.status_code == 200
        assert len(r.json()) >= 2

        # 8. health reflects the flow
        r = client.get("/api/v1/health")
        body = r.json()
        assert body["status"] == "ok"
        assert body["loans"] >= 1
    finally:
        clock.set_today(None)
