"""Event-driven flow wiring: intake -> underwriting -> origination -> docs.

Subscribes handlers on the bus so the end-to-end flow runs itself:

- ``application.submitted`` triggers the underwriting decision.
- ``application.decision`` (approved) auto-originates the loan, generates the
  promissory note + disclosure, and notifies the borrower.
- ``loan.created`` fires when the loan record is created.
- ``loan.disbursed`` sends the disbursement notification (after the disburse step).
- ``delinquency.escalated`` sends a delinquency alert.

Both the FastAPI app (``app.main``) and the CLI demo (``app.run_demo``) use
this wiring, so the API and the demo exercise the same event-driven flow.
"""

from __future__ import annotations

from app import clock
from app.audit import AuditLog
from app.documents import DocumentService
from app.events import EventBus
from app.models import NotificationKind, StoreIndex
from app.notifications import NotificationService
from app.origination import OriginationService
from app.underwriting import UnderwritingService


def wire_flow(
    bus: EventBus,
    store: StoreIndex,
    audit_log: AuditLog,
    underwriting: UnderwritingService,
    origination: OriginationService,
    documents: DocumentService,
    notifications: NotificationService,
) -> None:
    def on_application_submitted(event) -> None:
        underwriting.decide(event.payload["application_id"])

    def on_decision(event) -> None:
        app_id = event.payload["application_id"]
        application = store.find_application(app_id)
        if application is None or application.decision != "approved":
            return
        loan = origination.originate(app_id)
        documents.generate_promissory_note(loan)
        documents.generate_disclosure(loan)
        notifications.send(
            loan.borrower_id,
            NotificationKind.underwriting_decision,
            "Your loan was approved",
            f"Loan {loan.id}: ${loan.amount} at {loan.rate_percent}% APR, "
            f"monthly payment ${loan.monthly_payment}. (synthetic demo)",
        )

    def on_loan_disbursed(event) -> None:
        loan = store.find_loan(event.payload["loan_id"])
        if loan is None:
            return
        notifications.send(
            loan.borrower_id,
            NotificationKind.disbursement,
            "Loan disbursed",
            f"Loan {loan.id} disbursed ${loan.amount} on "
            f"{loan.disbursed_on}. (synthetic demo)",
        )

    def on_delinquency(event) -> None:
        loan = store.find_loan(event.payload["loan_id"])
        if loan is None:
            return
        notifications.send(
            loan.borrower_id,
            NotificationKind.delinquency_alert,
            "Payment past due",
            f"Loan {loan.id} is now {loan.delinquency_bucket.value} "
            f"({loan.delinquency_days} days past due). (synthetic demo)",
        )

    def on_forbearance(event) -> None:
        loan = store.find_loan(event.payload["loan_id"])
        if loan is None:
            return
        notifications.send(
            loan.borrower_id,
            NotificationKind.forbearance_confirmation,
            "Forbearance granted",
            f"Loan {loan.id} in forbearance until "
            f"{loan.forbearance_until}. (synthetic demo)",
        )

    bus.subscribe("application.submitted", on_application_submitted)
    bus.subscribe("application.decision", on_decision)
    bus.subscribe("loan.disbursed", on_loan_disbursed)
    bus.subscribe("delinquency.escalated", on_delinquency)
    bus.subscribe("loan.forbearance", on_forbearance)
