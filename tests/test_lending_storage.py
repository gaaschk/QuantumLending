from concurrent.futures import ThreadPoolExecutor
import json
import subprocess
import sys

from fastapi.testclient import TestClient

from app.documents import DocumentService
from app.main import app


def test_portfolio_survives_new_process(postgres_lending_client):
    with postgres_lending_client as client:
        before = client.get("/api/v1/clock").json()["today"]
        borrower = client.post("/api/v1/intake/borrowers", json={}).json()
        application = client.post("/api/v1/intake/applications", json={
            "borrower_id": borrower["id"], "amount": "20000.00", "term_months": 60,
        })
        assert application.status_code == 200 and application.json()["status"] == "originated"
        loan = client.get("/api/v1/servicing/loans").json()[0]
        assert client.post("/api/v1/origination/disburse", json={"loan_id": loan["id"]}).status_code == 200
        assert client.post("/api/v1/servicing/payments", json={
            "loan_id": loan["id"], "amount": loan["monthly_payment"],
        }).status_code == 200
        after = client.post("/api/v1/clock/advance", json={"days": 1}).json()["today"]
        assert after != before

    # A separate interpreter imports a fresh application and does not share
    # mutable runtime, clock, or audit objects with the writing process.
    code = """
from uuid import UUID
from fastapi.testclient import TestClient
from app.auth.dependencies import CurrentIdentity, get_current_identity, guard_private_api
from app.main import app
import json
app.dependency_overrides[guard_private_api] = lambda: None
app.dependency_overrides[get_current_identity] = lambda: CurrentIdentity(
    id=UUID(int=1), email='fixture@example.test', username='fixture',
    roles=['admin'], permissions=[], csrf_token='unused',
)
with TestClient(app) as client:
    paths = ['portfolio/summary', 'clock', 'servicing/loans', 'documents', 'audit']
    print(json.dumps({p: client.get('/api/v1/' + p).json() for p in paths}))
"""
    state = json.loads(subprocess.check_output([sys.executable, "-B", "-c", code], text=True))
    assert state["clock"]["today"] == after
    assert state["servicing/loans"][0]["id"] == loan["id"]
    assert state["servicing/loans"][0]["balance"] != loan["balance"]
    assert state["documents"][0]["content"]
    assert state["portfolio/summary"]["notifications"] > 0
    assert any(entry["action"] == "loan.disbursed" for entry in state["audit"])


def test_handler_failure_rolls_back_whole_application(postgres_lending_client, monkeypatch):
    client = TestClient(app, raise_server_exceptions=False)
    borrower = client.post("/api/v1/intake/borrowers", json={}).json()["id"]
    before = client.get("/api/v1/portfolio/summary").json()

    def fail(*_):
        raise RuntimeError("synthetic document listener failure")

    monkeypatch.setattr(DocumentService, "generate_disclosure", fail)
    response = client.post("/api/v1/intake/applications", json={
        "borrower_id": borrower, "amount": "20000.00", "term_months": 60,
    })
    assert response.status_code == 500
    assert client.get("/api/v1/portfolio/summary").json() == before


def test_concurrent_writers_do_not_lose_changes(postgres_lending_client):
    def create(i):
        with TestClient(app) as client:
            return client.post("/api/v1/intake/borrowers", json={"first_name": f"Fixture{i}"})

    with ThreadPoolExecutor(max_workers=6) as workers:
        responses = list(workers.map(create, range(12)))
    assert all(response.status_code == 200 for response in responses)
    ids = {row["id"] for row in postgres_lending_client.get("/api/v1/intake/borrowers").json()}
    assert ids == {response.json()["id"] for response in responses}
