# Loan Origination & Servicing (LOS) — MVP Plan

## Executive summary

This document describes the plan for a runnable MVP of a loan origination and
servicing (LOS) system for **US private student loans**, built as a FastAPI
prototype with in-memory stores, an in-process event bus, and synthetic demo
data only. The goal is to prove out the domain boundaries, data flow, and the
end-to-end lifecycle (apply → underwrite → originate → service) before any
real persistence, integrations, or regulatory work is considered.

## Goals

1. Establish clear **bounded contexts**: intake, underwriting, origination,
   servicing, documents, notifications, and an audit trail.
2. Make the happy path and a delinquency path **runnable and observable**
   via a CLI demo and REST endpoints.
3. Keep all money arithmetic exact with `Decimal` and serialize money as
   strings in JSON.
4. Make time a first-class, injectable concept so tests and the demo are
   deterministic (see `app/clock.py`).
5. Decouple services with a lightweight in-process event bus so the same
   wiring later maps to real message-based integration.

## Non-goals / scope boundaries

- **No real credit bureau calls.** Underwriting is a deterministic rule set
  over a synthetic credit score.
- **No real payment processing.** "Payments" are simulated postings; no
  external money movement, no ACH/card rails.
- **No PII.** Every borrower is fabricated (`jordan.demo@example.com`, etc.).
- **No regulatory/compliance claims.** Disclosures and statements are clearly
  labeled synthetic demo text, not legal documents. This system makes no
  attempt at truth-in-lending compliance, state licensing, or similar.
- **No real persistence.** State lives in memory for the lifetime of a
  process; a `data/` directory receives generated documents but the system
  does not treat it as a durable store.

## Architecture

- **Language/runtime:** Python 3.12+ (venv, FastAPI, pydantic v2, Decimal).
- **Bounded contexts:** one module per context under `app/`, each owning its
  own state transitions and raising domain events.
- **Event bus:** `app/events.py` — synchronous in-process pub/sub.
- **Composition root:** `app/runtime.py` builds a fully wired `Runtime`.
- **API layer:** `app/main.py` mounts FastAPI routes under `/api/v1` per
  domain, delegating to the runtime's services.

```
   intake ──▶ underwriting ──▶ origination ──▶ servicing
     │             │                 │              │
     │             ▼                 ▼              ▼
     └────────▶ documents ─────▶ notifications ◀── audit log
```

## Data model (first cut)

- `Borrower` — synthetic identity + credit score + income.
- `Application` — requested amount, term, status, decision metadata.
- `Loan` — amount, rate, term, amortization schedule, disbursements,
  payments, delinquency bucket, forbearance window.
- `AmortizationLine` — per-period payment/principal/interest/balance.
- `Document` — generated synthetic note/disclosure/statement text.
- `Notification` — simulated borrower communication.

## Flows

1. **Intake → Underwriting**: application submitted → event → underwriting
   rules → approved/declined with rate band.
2. **Origination**: approved → loan created, amortization built,
   disbursement scheduled, note + disclosure generated, borrower notified.
3. **Servicing**: payments posted (interest-first split), missed payments
   recorded, delinquency bucket escalates (current → grace → d30 → d60 → d90
   → default), forbearance is a placeholder that pauses the state machine.
4. **Audit**: every state change appends to an in-memory audit log.

## Security & privacy posture (synthetic data)

- All data is fabricated at runtime; nothing is loaded from or written to
  external systems.
- Documents written under `data/` are synthetic and gitignored.
- No authentication is present in the MVP; it is a local demo. Before any
  real deployment, authn/authz, encryption at rest, and audit retention would
  need real design work.

## Milestones

1. **M1 (this repo)** — runnable skeleton: domain modules, event bus, REST
   endpoints, CLI demo, tests.
2. **M2** — real persistence (Postgres), Alembic migrations.
3. **M3** — replace synthetic underwriting with pluggable scoring adapters.
4. **M4** — real statement generation, payment scheduling, and an actual
   borrower-facing portal.

## Risks / open questions

- Rate bands and underwriting rules are illustrative, not market-accurate.
- Amortization uses a 30-day month approximation for date math; real systems
  need calendar-accurate accrual.
- Forbearance is a placeholder: it sets a status and a window but does not
  re-amortize the remaining schedule.
- The in-process bus is single-threaded and synchronous; production would
  need durable messaging.
- No idempotency keys on POST endpoints yet.

## Acceptance criteria for M1

- [x] `python -m app.run_demo` prints the full timeline deterministically.
- [x] `pytest -q` passes (amortization math, underwriting bands, servicing
      state machine, end-to-end flow, audit completeness).
- [x] `uvicorn app.main:app --reload` serves `/api/v1/health` and the
      domain endpoints.
- [x] Money is `Decimal` everywhere and serialized as strings.
- [x] All data is synthetic; scope is stated in the README.
