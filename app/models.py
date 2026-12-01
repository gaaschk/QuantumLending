"""Canonical domain models for the LOS prototype.

These pydantic models are the single source of truth used by the domain
services, the FastAPI layer, and the demo runner. All money fields are
``Decimal``; API responses serialize them as strings (see ``app/json.py``).

Synthetic demo data only — never real borrower information.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


# --------------------------------------------------------------------------
# Enums (state machines live in the domain services)
# --------------------------------------------------------------------------


class ApplicationStatus(str, Enum):
    submitted = "submitted"
    underwriting = "underwriting"
    approved = "approved"
    declined = "declined"
    originated = "originated"


class LoanStatus(str, Enum):
    active = "active"
    forbearance = "forbearance"
    paid = "paid"
    defaulted = "defaulted"


class DelinquencyBucket(str, Enum):
    current = "current"
    grace = "grace"
    d30 = "d30"
    d60 = "d60"
    d90 = "d90"
    default = "default"


class PaymentStatus(str, Enum):
    posted = "posted"
    missed = "missed"


class DisbursementStatus(str, Enum):
    scheduled = "scheduled"
    paid = "paid"


class DocumentKind(str, Enum):
    promissory_note = "promissory_note"
    disclosure = "disclosure"
    statement = "statement"


class NotificationKind(str, Enum):
    application_confirmation = "application_confirmation"
    underwriting_decision = "underwriting_decision"
    disbursement = "disbursement"
    statement = "statement"
    delinquency_alert = "delinquency_alert"
    forbearance_confirmation = "forbearance_confirmation"


# --------------------------------------------------------------------------
# Entities
# --------------------------------------------------------------------------


class Borrower(BaseModel):
    id: str = Field(default_factory=lambda: new_id("brw"))
    first_name: str = "Alex"
    last_name: str = "Sample"
    email: str = "alex.sample@example.com"
    dob: date = Field(default_factory=lambda: date(2004, 6, 15))
    credit_score: int = 730
    annual_income: Decimal = Decimal("45000.00")


class Application(BaseModel):
    id: str = Field(default_factory=lambda: new_id("app"))
    borrower_id: str
    amount: Decimal
    term_months: int = 120
    status: ApplicationStatus = ApplicationStatus.submitted
    submitted_on: date
    decided_on: Optional[date] = None          # set by underwriting
    decision: Optional[str] = None             # "approved" | "declined"
    risk_band: Optional[str] = None            # e.g. "prime"
    rate_percent: Optional[Decimal] = None     # annual rate awarded
    reason: Optional[str] = None               # decline/reason text


class AmortizationLine(BaseModel):
    period: int = 0
    date: date
    payment: Decimal = Decimal("0.00")
    principal: Decimal = Decimal("0.00")
    interest: Decimal = Decimal("0.00")
    balance: Decimal


class Disbursement(BaseModel):
    id: str = Field(default_factory=lambda: new_id("disb"))
    date: date
    amount: Decimal
    status: DisbursementStatus = DisbursementStatus.scheduled
    paid_on: Optional[date] = None


class Payment(BaseModel):
    id: str = Field(default_factory=lambda: new_id("pmt"))
    loan_id: str
    date: date
    amount: Decimal
    principal: Decimal
    interest: Decimal
    status: PaymentStatus = PaymentStatus.posted


class Loan(BaseModel):
    id: str = Field(default_factory=lambda: new_id("ln"))
    application_id: str
    borrower_id: str
    amount: Decimal
    rate_percent: Decimal
    term_months: int
    status: LoanStatus = LoanStatus.active
    disbursed_on: date
    maturity_date: date
    monthly_payment: Decimal
    balance: Decimal
    next_payment_date: Optional[date] = None
    delinquency_bucket: DelinquencyBucket = DelinquencyBucket.current
    delinquency_days: int = 0
    forbearance_until: Optional[date] = None
    amortization: List[AmortizationLine] = Field(default_factory=list)
    disbursements: List[Disbursement] = Field(default_factory=list)
    payments: List[Payment] = Field(default_factory=list)


class Document(BaseModel):
    id: str = Field(default_factory=lambda: new_id("doc"))
    loan_id: str
    kind: DocumentKind
    content: str
    created_at: date


class Notification(BaseModel):
    id: str = Field(default_factory=lambda: new_id("ntf"))
    borrower_id: str
    kind: NotificationKind
    channel: str = "email"
    subject: str
    body: str
    sent_at: date


# --------------------------------------------------------------------------
# Store index
# --------------------------------------------------------------------------


class StoreIndex(BaseModel):
    """Everything held in memory; optionally snapshotted as JSON under data/."""

    borrowers: List[Borrower] = Field(default_factory=list)
    applications: List[Application] = Field(default_factory=list)
    loans: List[Loan] = Field(default_factory=list)
    documents: List[Document] = Field(default_factory=list)
    notifications: List[Notification] = Field(default_factory=list)

    def find_borrower(self, borrower_id: str) -> Optional[Borrower]:
        return next((b for b in self.borrowers if b.id == borrower_id), None)

    def find_application(self, application_id: str) -> Optional[Application]:
        return next((a for a in self.applications if a.id == application_id), None)

    def find_loan(self, loan_id: str) -> Optional[Loan]:
        return next((l for l in self.loans if l.id == loan_id), None)

    def add(self, obj: BaseModel) -> None:
        if isinstance(obj, Borrower):
            self.borrowers.append(obj)
        elif isinstance(obj, Application):
            self.applications.append(obj)
        elif isinstance(obj, Loan):
            self.loans.append(obj)
        elif isinstance(obj, Document):
            self.documents.append(obj)
        elif isinstance(obj, Notification):
            self.notifications.append(obj)
        else:  # pragma: no cover
            raise TypeError(f"unsupported type stored: {type(obj)}")
