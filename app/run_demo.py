"""End-to-end CLI demo: apply -> underwrite -> originate -> service the loan.

Run with::

    python -m app.run_demo

The clock is pinned so the whole timeline is reproducible. Everything is
synthetic demo data; no real credit decisions or payments happen here.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from app import clock
from app.runtime import Runtime

DATA_DIR = Path("data")


def banner(text: str) -> None:
    print(f"\n=== {text} ===")


def main() -> None:
    clock.set_today(clock.date(2026, 1, 15))
    rt = Runtime.build(data_dir=DATA_DIR)

    banner("Day 1 — Intake")
    borrower = rt.intake.create_borrower(
        first_name="Jordan",
        last_name="Demo",
        email="jordan.demo@example.com",
        dob=clock.date(2003, 9, 1),
        credit_score=730,
        annual_income=Decimal("52000.00"),
    )
    print(f"borrower {borrower.id} created (synthetic identity)")
    application = rt.intake.submit_application(
        borrower_id=borrower.id,
        amount=Decimal("20000.00"),
        term_months=60,
    )
    print(f"application {application.id}: ${application.amount} over "
          f"{application.term_months} months")

    # The bus reacts: underwriting decides, origination creates the loan,
    # documents + notifications are generated automatically.
    banner("Underwriting (event-driven)")
    application = rt.store.find_application(application.id)
    print(f"decision: {application.decision} "
          f"(band={application.risk_band}, rate={application.rate_percent}%)")

    banner("Origination (event-driven)")
    loan = rt.store.loans[-1]
    print(f"loan {loan.id}: ${loan.amount} at {loan.rate_percent}% for "
          f"{loan.term_months} months")
    print(f"monthly payment: ${loan.monthly_payment}")
    print(f"first payment due: {loan.next_payment_date}")
    print(f"amortization: {len(loan.amortization)} periods; final balance "
          f"${loan.amortization[-1].balance}")

    banner("Disbursement")
    rt.origination.disburse(loan.id)
    loan = rt.store.find_loan(loan.id)
    print(f"disbursed ${loan.disbursements[0].amount} "
          f"(paid on {loan.disbursements[0].paid_on})")
    for n in rt.notifications.list_for(borrower.id):
        if n.kind.value == "disbursement":
            print(f"notification: [{n.kind.value}] {n.subject}")

    banner("Documents generated (data/)")
    for doc in rt.store.documents:
        print(f"- {doc.id} ({doc.kind.value}) -> data/")

    banner("Notifications sent")
    for n in rt.notifications.list_for(borrower.id):
        print(f"- {n.sent_at}: [{n.kind.value}] {n.subject}")

    banner("Servicing — months of on-time payments")
    # Pay month 1 on its due date.
    due = loan.next_payment_date
    clock.set_today(due)
    rt.servicing.post_payment(loan.id, loan.monthly_payment)
    loan = rt.store.find_loan(loan.id)
    loan.next_payment_date = clock.date(2026, 2, 15)
    print(f"paid ${loan.monthly_payment} on {due}; balance ${loan.balance}")

    banner("Servicing — simulate a missed payment and delinquency")
    # Next payment due 2026-03-17; skip it and advance the clock.
    loan.next_payment_date = clock.date(2026, 3, 17)
    clock.set_today(clock.date(2026, 3, 17))
    rt.servicing.record_missed_payment(loan.id)
    clock.set_today(clock.date(2026, 4, 20))  # 34 days past due -> d30
    bucket = rt.servicing.update_delinquency(loan.id)
    loan = rt.store.find_loan(loan.id)
    print(f"missed payment recorded on 2026-03-17; 34 days past due -> "
          f"bucket {bucket.value}")

    banner("Forbearance (placeholder)")
    rt.servicing.place_in_forbearance(loan.id, clock.date(2026, 7, 20))
    loan = rt.store.find_loan(loan.id)
    print(f"loan status: {loan.status.value}; forbearance until "
          f"{loan.forbearance_until}")

    banner("Audit log (state changes)")
    for e in rt.audit_log.entries:
        print(f"- {e.ts} {e.actor:13s} {e.action}")

    banner("Done")
    print(f"borrower={borrower.id} application={application.id} loan={loan.id}")


if __name__ == "__main__":
    main()
