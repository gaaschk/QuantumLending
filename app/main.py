"""FastAPI application wiring the LOS domain services under /api/v1.

Each bounded context (intake, underwriting, origination, servicing, documents,
notifications) exposes REST-like endpoints. Each request loads its portfolio
from PostgreSQL. Writes and the synchronous event flow commit together.

All money crosses the wire as strings (see ``app.json.MoneyJSONResponse``).
Everything is synthetic demo data.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, List, Optional

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app import clock
from app.auth.admin import router as admin_router
from app.auth.dependencies import guard_private_api, require_lending_admin, route_path
from app.auth.http import AuthHTTPPolicy
from app.auth.router import router as auth_router
from app.clock import today
from app.json import MoneyJSONResponse
from app.frontend import PUBLIC_ASSETS, render_shell, static_asset
from app.db import get_db
from app.lending_storage import LendingState, portfolio_runtime
from app.models import LoanStatus

Db = Annotated[Session, Depends(get_db)]


app = FastAPI(
    title="Loan Origination & Servicing (LOS) API",
    description=(
        "Synthetic-data MVP for US private student loans. Not connected to "
        "real credit bureaus, payment rails, or regulatory systems."
    ),
    version="0.1.0",
    default_response_class=MoneyJSONResponse,
    dependencies=[Depends(guard_private_api)],
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    redirect_slashes=False,
)
app.add_middleware(AuthHTTPPolicy)
app.include_router(auth_router, prefix="/api/v1")
app.include_router(admin_router, prefix="/api/v1")
lending = APIRouter(prefix="/api/v1", dependencies=[Depends(require_lending_admin)])


@app.exception_handler(RequestValidationError)
async def safe_validation_error(request: Request, exc: RequestValidationError):
    path = route_path(request.scope)
    if path == "/api/v1/auth/login":
        return JSONResponse({"detail": "Invalid email or password"}, status_code=401)
    if path.startswith(("/api/v1/auth/", "/api/v1/admin/")):
        return JSONResponse({"detail": "Invalid request"}, status_code=422)
    return await request_validation_exception_handler(request, exc)


@app.exception_handler(SQLAlchemyError)
async def database_unavailable(_: Request, __: SQLAlchemyError):
    return JSONResponse({"detail": "Database operation unavailable"}, status_code=503)

# ---------------------------------------------------------------------------
# Request models (wire format; money arrives as strings)
# ---------------------------------------------------------------------------


class BorrowerCreate(BaseModel):
    first_name: str = "Alex"
    last_name: str = "Sample"
    email: str = "alex.sample@example.com"
    dob: date = date(2004, 6, 15)
    credit_score: int = 730
    annual_income: str = "45000.00"


class ApplicationCreate(BaseModel):
    borrower_id: str
    amount: str  # money as string
    term_months: int = 120


class DecisionRequest(BaseModel):
    application_id: str


class OriginateRequest(BaseModel):
    application_id: str


class PaymentRequest(BaseModel):
    loan_id: str
    amount: str


class ForbearanceRequest(BaseModel):
    loan_id: str
    until: date


class DisburseRequest(BaseModel):
    loan_id: str


class ClockAdvanceRequest(BaseModel):
    days: int = 1


# ---------------------------------------------------------------------------
# Intake
# ---------------------------------------------------------------------------


@lending.post("/intake/borrowers", tags=["intake"])
def create_borrower(db: Db, req: BorrowerCreate):
    with portfolio_runtime(db, write=True) as rt:
        borrower = rt.intake.create_borrower(
            first_name=req.first_name,
            last_name=req.last_name,
            email=req.email,
            dob=req.dob,
            credit_score=req.credit_score,
            annual_income=Decimal(req.annual_income),
        )
        return borrower.model_dump(mode="json")


@lending.post("/intake/applications", tags=["intake"])
def submit_application(db: Db, req: ApplicationCreate):
    with portfolio_runtime(db, write=True) as rt:
        application = rt.intake.submit_application(
            borrower_id=req.borrower_id,
            amount=Decimal(req.amount),
            term_months=req.term_months,
        )
        return application.model_dump(mode="json")


@lending.get("/intake/borrowers", tags=["intake"])
def list_borrowers(db: Db):
    """List borrowers (summary fields, newest last)."""
    with portfolio_runtime(db, write=False) as rt:
        return [
            {
                "id": b.id,
                "first_name": b.first_name,
                "last_name": b.last_name,
                "email": b.email,
                "credit_score": b.credit_score,
            }
            for b in rt.store.borrowers
        ]


@lending.get("/intake/applications", tags=["intake"])
def list_applications(db: Db, borrower_id: Optional[str] = None):
    with portfolio_runtime(db, write=False) as rt:
        return [a.model_dump(mode="json") for a in rt.intake.list_applications(borrower_id)]


# ---------------------------------------------------------------------------
# Underwriting
# ---------------------------------------------------------------------------


@lending.post("/underwriting/decide", tags=["underwriting"])
def decide(db: Db, req: DecisionRequest):
    with portfolio_runtime(db, write=True) as rt:
        application = rt.underwriting.decide(req.application_id)
        return application.model_dump(mode="json")


# ---------------------------------------------------------------------------
# Origination
# ---------------------------------------------------------------------------


@lending.post("/origination/originate", tags=["origination"])
def originate(db: Db, req: OriginateRequest):
    with portfolio_runtime(db, write=True) as rt:
        loan = rt.origination.originate(req.application_id)
        return loan.model_dump(mode="json")


@lending.post("/origination/disburse", tags=["origination"])
def disburse(db: Db, req: DisburseRequest):
    with portfolio_runtime(db, write=True) as rt:
        try:
            loan = rt.origination.disburse(req.loan_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="loan not found")
        return loan.model_dump(mode="json")


# ---------------------------------------------------------------------------
# Servicing
# ---------------------------------------------------------------------------


@lending.post("/servicing/payments", tags=["servicing"])
def post_payment(db: Db, req: PaymentRequest):
    with portfolio_runtime(db, write=True) as rt:
        payment = rt.servicing.post_payment(req.loan_id, Decimal(req.amount))
        return payment.model_dump(mode="json")


@lending.post("/servicing/payments/missed", tags=["servicing"])
def record_missed(db: Db, req: DisburseRequest):
    with portfolio_runtime(db, write=True) as rt:
        payment = rt.servicing.record_missed_payment(req.loan_id)
        return payment.model_dump(mode="json")


@lending.post("/servicing/forbearance", tags=["servicing"])
def forbearance(db: Db, req: ForbearanceRequest):
    with portfolio_runtime(db, write=True) as rt:
        loan = rt.servicing.place_in_forbearance(req.loan_id, req.until)
        return loan.model_dump(mode="json")


@lending.get("/servicing/loans/{loan_id}", tags=["servicing"])
def get_loan(db: Db, loan_id: str):
    with portfolio_runtime(db, write=False) as rt:
        loan = rt.store.find_loan(loan_id)
        if loan is None:
            raise HTTPException(status_code=404, detail="loan not found")
        return loan.model_dump(mode="json")


@lending.get("/servicing/loans", tags=["servicing"])
def list_loans(db: Db):
    """List loans with summary fields (borrower name, status, bucket, balance)."""
    with portfolio_runtime(db, write=False) as rt:
        result = []
        for loan in rt.store.loans:
            borrower = rt.store.find_borrower(loan.borrower_id)
            result.append(
                {
                    "id": loan.id,
                    "application_id": loan.application_id,
                    "borrower_id": loan.borrower_id,
                    "borrower_name": (
                        f"{borrower.first_name} {borrower.last_name}"
                        if borrower else ""
                    ),
                    "status": loan.status.value,
                    "delinquency_bucket": loan.delinquency_bucket.value,
                    "delinquency_days": loan.delinquency_days,
                    "amount": str(loan.amount),
                    "balance": str(loan.balance),
                    "monthly_payment": str(loan.monthly_payment),
                    "rate_percent": str(loan.rate_percent),
                    "term_months": loan.term_months,
                    "disbursed_on": loan.disbursed_on.isoformat(),
                    "next_payment_date": (
                        loan.next_payment_date.isoformat()
                        if loan.next_payment_date else None
                    ),
                }
            )
        return result


# ---------------------------------------------------------------------------
# Documents / notifications / audit
# ---------------------------------------------------------------------------


@lending.get("/documents", tags=["documents"])
def list_documents(db: Db, loan_id: Optional[str] = None):
    with portfolio_runtime(db, write=False) as rt:
        return [d.model_dump(mode="json") for d in rt.documents.list_documents(loan_id)]


@lending.get("/notifications", tags=["notifications"])
def list_notifications(db: Db, borrower_id: str):
    with portfolio_runtime(db, write=False) as rt:
        return [n.model_dump(mode="json") for n in rt.notifications.list_for(borrower_id)]


@lending.get("/audit", tags=["audit"])
def get_audit_log(db: Db):
    with portfolio_runtime(db, write=False) as rt:
        documents = {doc.id: doc for doc in rt.store.documents}
        notifications = {note.id: note for note in rt.store.notifications}
        rows = []
        for entry in rt.audit_log.entries:
            row = {
                "ts": str(entry.ts),
                "actor": entry.actor,
                "action": entry.action,
                "subject_type": entry.subject_type,
                "subject_id": entry.subject_id,
                "detail": entry.detail,
            }
            # Look up the exact archived artifact, not the loan's current
            # terms or the borrower's most recent decision.
            if entry.action == "document.generated" and entry.subject_type == "document":
                if doc := documents.get(entry.subject_id):
                    title, _, body = doc.content.partition("\n")
                    row["context"] = {"title": title, "text": body.strip()}
            elif entry.action == "notification.sent" and entry.subject_type == "notification":
                if note := notifications.get(entry.subject_id):
                    row["context"] = {"title": note.subject, "text": note.body}
            rows.append(row)
        return rows


# ---------------------------------------------------------------------------
# Demo clock
# ---------------------------------------------------------------------------


@lending.get("/clock", tags=["clock"])
def get_clock(db: Db):
    with portfolio_runtime(db, write=False) as rt:
        return {"today": today().isoformat()}


@lending.post("/clock/advance", tags=["clock"])
def advance_clock(db: Db, req: ClockAdvanceRequest):
    """Advance the demo clock by *days*; returns the new 'today'.

    Also re-evaluates delinquency for every active loan (mirrors the demo:
    as time moves, past-due loans escalate their bucket).
    """
    with portfolio_runtime(db, write=True) as rt:
        clock.advance(req.days)
        for loan in rt.store.loans:
            if loan.status == LoanStatus.active:
                rt.servicing.update_delinquency(loan.id)
        return {"today": today().isoformat(), "days": req.days}


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------


@app.get("/api/v1/health", tags=["health"])
def health():
    # Operational liveness remains available before login or if PostgreSQL is down.
    from app import db

    try:
        with db.engine.connect() as conn:
            if conn.scalar(select(LendingState.id).where(LendingState.id == 1)) == 1:
                return {"status": "ok", "db": "ok", "lending_storage": "postgresql"}
    except SQLAlchemyError:
        pass
    return {"status": "ok", "db": "error"}


@lending.get("/portfolio/summary", tags=["portfolio"])
def portfolio_summary(db: Db):
    with portfolio_runtime(db, write=False) as rt:
        return {
            "borrowers": len(rt.store.borrowers),
            "applications": len(rt.store.applications),
            "loans": len(rt.store.loans),
            "documents": len(rt.store.documents),
            "notifications": len(rt.store.notifications),
            "audit_entries": len(rt.audit_log.entries),
        }


# ---------------------------------------------------------------------------
# Static frontend (no Node build step)
# ---------------------------------------------------------------------------
app.include_router(lending)

# Serve only the browser shell and named assets, never a directory mount.
app.add_api_route("/", render_shell, methods=["GET"], include_in_schema=False)
for _url, _name in PUBLIC_ASSETS.items():
    if _url != "/":
        app.add_api_route(_url, static_asset(_url, _name), methods=["GET"], include_in_schema=False)
