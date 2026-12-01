"""Underwriting rule tests (synthetic scoring)."""

from __future__ import annotations

from decimal import Decimal

from app import clock
from app.audit import AuditLog
from app.events import EventBus
from app.models import Application, Borrower, StoreIndex
from app.underwriting import UnderwritingService


def _make_service(score=730, amount="20000", term=60):
    bus = EventBus()
    store = StoreIndex()
    audit_log = AuditLog()
    svc = UnderwritingService(bus, store, audit_log)
    borrower = Borrower(id="brw_test", credit_score=score)
    store.add(borrower)
    app = Application(
        borrower_id="brw_test",
        amount=Decimal(amount),
        term_months=term,
        submitted_on=clock.date(2026, 1, 15),
    )
    store.add(app)
    return svc, app, bus


def test_super_prime_band_rate():
    svc, app, _ = _make_service(score=730)
    out = svc.decide(app.id)
    assert out.decision == "approved"
    assert out.risk_band == "super-prime"
    assert out.rate_percent == Decimal("5.50")


def test_prime_band_rate():
    svc, app, _ = _make_service(score=680)
    out = svc.decide(app.id)
    assert out.decision == "approved"
    assert out.risk_band == "prime"
    assert out.rate_percent == Decimal("6.50")


def test_decline_below_credit_floor():
    svc, app, _ = _make_service(score=580)
    out = svc.decide(app.id)
    assert out.decision == "declined"
    assert out.status == "declined"
    assert "below floor" in out.reason


def test_decline_amount_too_high():
    svc, app, _ = _make_service(amount="150000")
    out = svc.decide(app.id)
    assert out.decision == "declined"


def test_decision_event_published():
    svc, app, bus = _make_service()
    seen = []
    bus.subscribe("application.decision", lambda e: seen.append(e.payload))
    svc.decide(app.id)
    assert seen and seen[0]["approved"] is True
