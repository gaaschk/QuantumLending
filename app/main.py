"""FastAPI application wiring the LOS domain services under /api/v1.

Each bounded context (intake, underwriting, origination, servicing, documents,
notifications) exposes REST-like endpoints. State lives in one in-memory
``StoreIndex`` shared by the services, which is how cross-service data is
shared in this MVP; services communicate through the in-process event bus.

All money crosses the wire as strings (see ``app.json.MoneyJSONResponse``).
Everything is synthetic demo data.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.exc import SQLAlchemyError

from app import clock
from app.audit import AuditLog
from app.auth.admin import router as admin_router
from app.auth.dependencies import PUBLIC_ASSETS, guard_private_api, require_lending_admin, route_path
from app.auth.http import AuthHTTPPolicy
from app.auth.router import router as auth_router
from app.clock import today
from app.documents import DocumentService
from app.events import EventBus
from app.intake import IntakeService
from app.json import MoneyJSONResponse
from app.models import LoanStatus, StoreIndex
from app.notifications import NotificationService
from app.origination import OriginationService
from app.runtime import Runtime
from app.servicing import ServicingService
from app.underwriting import UnderwritingService

import os


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield
    # Save a JSON snapshot on clean shutdown when LOS_SNAPSHOT=1.
    # (Runs *after* yield, i.e. during shutdown — never at startup.)
    if os.environ.get("LOS_SNAPSHOT", "0") == "1":
        from app.snapshot import save_snapshot

        save_snapshot(_store, _DATA_DIR)


app = FastAPI(
    title="Loan Origination & Servicing (LOS) API",
    description=(
        "Synthetic-data MVP for US private student loans. Not connected to "
        "real credit bureaus, payment rails, or regulatory systems."
    ),
    version="0.1.0",
    default_response_class=MoneyJSONResponse,
    lifespan=lifespan,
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
# Composition root: one store + one bus shared in memory, injectable clock
# ---------------------------------------------------------------------------

_DATA_DIR = Path(os.environ.get("LOS_DATA_DIR", "data"))
# Pin the demo clock at startup so the header clock and /api/v1/clock/advance
# behave like the run_demo clock: advancing actually moves "today".
clock.set_today(clock.today())
_rt = Runtime.build(data_dir=_DATA_DIR)
_audit_log = _rt.audit_log
_bus = _rt.bus
_store = _rt.store

# Optional JSON snapshot persistence (LOS_SNAPSHOT=1); off by default so the
# demo always starts from a clean in-memory state.
if os.environ.get("LOS_SNAPSHOT", "0") == "1":
    from app.snapshot import load_snapshot

    restored = load_snapshot(_DATA_DIR)
    if restored is not None:
        _rt.store.borrowers = restored.borrowers
        _rt.store.applications = restored.applications
        _rt.store.loans = restored.loans
        _rt.store.documents = restored.documents
        _rt.store.notifications = restored.notifications

intake = _rt.intake
underwriting = _rt.underwriting
origination = _rt.origination
servicing = _rt.servicing
docsvc = _rt.documents
notifications = _rt.notifications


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
def create_borrower(req: BorrowerCreate):
    borrower = intake.create_borrower(
        first_name=req.first_name,
        last_name=req.last_name,
        email=req.email,
        dob=req.dob,
        credit_score=req.credit_score,
        annual_income=Decimal(req.annual_income),
    )
    return borrower.model_dump(mode="json")


@lending.post("/intake/applications", tags=["intake"])
def submit_application(req: ApplicationCreate):
    application = intake.submit_application(
        borrower_id=req.borrower_id,
        amount=Decimal(req.amount),
        term_months=req.term_months,
    )
    return application.model_dump(mode="json")


@lending.get("/intake/borrowers", tags=["intake"])
def list_borrowers():
    """List borrowers (summary fields, newest last)."""
    return [
        {
            "id": b.id,
            "first_name": b.first_name,
            "last_name": b.last_name,
            "email": b.email,
            "credit_score": b.credit_score,
        }
        for b in _store.borrowers
    ]


@lending.get("/intake/applications", tags=["intake"])
def list_applications(borrower_id: Optional[str] = None):
    return [a.model_dump(mode="json") for a in intake.list_applications(borrower_id)]


# ---------------------------------------------------------------------------
# Underwriting
# ---------------------------------------------------------------------------


@lending.post("/underwriting/decide", tags=["underwriting"])
def decide(req: DecisionRequest):
    application = underwriting.decide(req.application_id)
    return application.model_dump(mode="json")


# ---------------------------------------------------------------------------
# Origination
# ---------------------------------------------------------------------------


@lending.post("/origination/originate", tags=["origination"])
def originate(req: OriginateRequest):
    loan = origination.originate(req.application_id)
    return loan.model_dump(mode="json")


@lending.post("/origination/disburse", tags=["origination"])
def disburse(req: DisburseRequest):
    try:
        loan = origination.disburse(req.loan_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="loan not found")
    return loan.model_dump(mode="json")


# ---------------------------------------------------------------------------
# Servicing
# ---------------------------------------------------------------------------


@lending.post("/servicing/payments", tags=["servicing"])
def post_payment(req: PaymentRequest):
    payment = servicing.post_payment(req.loan_id, Decimal(req.amount))
    return payment.model_dump(mode="json")


@lending.post("/servicing/payments/missed", tags=["servicing"])
def record_missed(req: DisburseRequest):
    payment = servicing.record_missed_payment(req.loan_id)
    return payment.model_dump(mode="json")


@lending.post("/servicing/forbearance", tags=["servicing"])
def forbearance(req: ForbearanceRequest):
    loan = servicing.place_in_forbearance(req.loan_id, req.until)
    return loan.model_dump(mode="json")


@lending.get("/servicing/loans/{loan_id}", tags=["servicing"])
def get_loan(loan_id: str):
    loan = _store.find_loan(loan_id)
    if loan is None:
        raise HTTPException(status_code=404, detail="loan not found")
    return loan.model_dump(mode="json")


@lending.get("/servicing/loans", tags=["servicing"])
def list_loans():
    """List loans with summary fields (borrower name, status, bucket, balance)."""
    result = []
    for loan in _store.loans:
        borrower = _store.find_borrower(loan.borrower_id)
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
def list_documents(loan_id: Optional[str] = None):
    return [d.model_dump(mode="json") for d in docsvc.list_documents(loan_id)]


@lending.get("/notifications", tags=["notifications"])
def list_notifications(borrower_id: str):
    return [n.model_dump(mode="json") for n in notifications.list_for(borrower_id)]


@lending.get("/audit", tags=["audit"])
def get_audit_log():
    return [
        {
            "ts": str(e.ts),
            "actor": e.actor,
            "action": e.action,
            "subject_type": e.subject_type,
            "subject_id": e.subject_id,
            "detail": e.detail,
        }
        for e in _audit_log.entries
    ]


# ---------------------------------------------------------------------------
# Demo clock
# ---------------------------------------------------------------------------


@lending.get("/clock", tags=["clock"])
def get_clock():
    return {"today": today().isoformat()}


@lending.post("/clock/advance", tags=["clock"])
def advance_clock(req: ClockAdvanceRequest):
    """Advance the demo clock by *days*; returns the new 'today'.

    Also re-evaluates delinquency for every active loan (mirrors the demo:
    as time moves, past-due loans escalate their bucket).
    """
    clock.advance(req.days)
    for loan in _store.loans:
        if loan.status == LoanStatus.active:
            servicing.update_delinquency(loan.id)
    return {"today": today().isoformat(), "days": req.days}


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------


@app.get("/api/v1/health", tags=["health"])
def health():
    # Operational liveness remains available before login or if PostgreSQL is down.
    from app.db import check_db

    return {"status": "ok", "db": "ok" if check_db() else "error"}


@lending.get("/portfolio/summary", tags=["portfolio"])
def portfolio_summary():
    return {
        "borrowers": len(_store.borrowers),
        "applications": len(_store.applications),
        "loans": len(_store.loans),
        "documents": len(_store.documents),
        "notifications": len(_store.notifications),
        "audit_entries": len(_audit_log.entries),
    }


# ---------------------------------------------------------------------------
# Static frontend (no Node build step)
# ---------------------------------------------------------------------------
app.include_router(lending)

# Serve only the browser shell and named assets, never a directory mount.
_FRONTEND_DIR = Path(__file__).resolve().parent.parent / "static"


def _static_file(file_path: Path):
    def serve():
        return FileResponse(file_path)
    return serve


for _url, _name in PUBLIC_ASSETS.items():
    _asset = _FRONTEND_DIR / _name
    if _asset.is_file():
        app.add_api_route(_url, _static_file(_asset), methods=["GET"], include_in_schema=False)
