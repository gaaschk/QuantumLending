"""Documents: generate synthetic note/disclosure/statement text into data/."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from app import audit, clock, events
from app.models import (
    Document,
    DocumentKind,
    Loan,
    StoreIndex,
)


class DocumentService:
    def __init__(self, bus: events.EventBus, store: StoreIndex,
                 audit_log: audit.AuditLog, data_dir: Path | None) -> None:
        self.bus = bus
        self.store = store
        self.audit = audit_log
        self.data_dir = data_dir
        if self.data_dir is not None:
            self.data_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------

    def generate_promissory_note(self, loan: Loan) -> Document:
        content = (
            f"SYNTHETIC PROMISSORY NOTE (demo)\n"
            f"Loan {loan.id} for borrower {loan.borrower_id}\n"
            f"Principal ${loan.amount} at {loan.rate_percent}% APR over "
            f"{loan.term_months} months.\n"
            f"Monthly payment ${loan.monthly_payment}. This is generated "
            f"synthetic text, not a legal document."
        )
        return self._create(loan, DocumentKind.promissory_note, content)

    def generate_disclosure(self, loan: Loan) -> Document:
        content = (
            f"SYNTHETIC DISCLOSURE (demo)\n"
            f"Loan {loan.id}: APR {loan.rate_percent}%, term {loan.term_months} "
            f"months, maturity {loan.maturity_date}. Interest accrues daily on "
            f"the outstanding principal. Synthetic demo text, not a legal "
            f"document."
        )
        return self._create(loan, DocumentKind.disclosure, content)

    def generate_statement(self, loan) -> Document:
        content = (
            f"SYNTHETIC STATEMENT (demo)\n"
            f"Loan {loan.id} as of {clock.today()}\n"
            f"Outstanding balance ${loan.balance}. Next payment "
            f"${loan.monthly_payment} due {loan.next_payment_date}. Delinquency "
            f"bucket: {loan.delinquency_bucket.value}."
        )
        return self._create(loan, DocumentKind.statement, content)

    # ------------------------------------------------------------------

    def _create(self, loan: Loan, kind: DocumentKind, content: str) -> Document:
        doc = Document(loan_id=loan.id, kind=kind, content=content,
                       created_at=clock.today())
        self.store.add(doc)
        detail = {"loan_id": loan.id, "kind": kind.value}
        if self.data_dir is not None:
            path = self.data_dir / f"{doc.id}_{kind.value}.txt"
            path.write_text(content, encoding="utf-8")
            detail["path"] = str(path)
        self.audit.record(
            "documents", "document.generated", "document", doc.id,
            detail,
        )
        return doc

    def list_documents(self, loan_id: Optional[str] = None):
        docs = self.store.documents
        if loan_id:
            docs = [d for d in docs if d.loan_id == loan_id]
        return docs
