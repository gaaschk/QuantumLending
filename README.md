# Loan Origination & Servicing (LOS) — MVP

A runnable prototype of a US **private student loan** origination and
servicing system, built with FastAPI and synthetic data only.

> **Scope warning:** everything in this repo is **synthetic demo data**.
> There are no real credit checks, no real payment processing, no PII, and
> **no claim of regulatory or compliance readiness**. Documents generated
> under `data/` are explicitly labeled synthetic and are not legal documents.

## Run locally (no Docker)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
# run the API
uvicorn app.main:app --reload --port 8000
# in another shell, run the end-to-end demo
python -m app.run_demo
```

## Run with Docker Compose

```bash
docker compose up --build
# API available on http://localhost:8050 (host 8050 -> container 8000)
```

The `./data` directory is mounted into the container at `/app/data` and holds
generated documents plus (when `LOS_SNAPSHOT=1`) a JSON snapshot of the
in-memory stores on shutdown.

## Run tests

```bash
pytest -q
```

## How data flows between services

Services are decoupled by an in-process event bus (`app/events.py`); the
subscriptions that turn events into cross-service side effects live in
`app/wiring.py`, and the composition root (`app/runtime.py`) assembles the
whole flow. One shared in-memory `StoreIndex` holds all entities.

```
 Applicant Intake
       │  (application.submitted)
       ▼
 Underwriting ── declined ──▶ (stop)
       │  (application.decision: approved)
       ▼
 Loan Origination
   ├── creates Loan + amortization schedule
   ├── schedules/pays disbursement
       │  (loan.created)
       ▼
 Servicing ──▶ payments, delinquency buckets, forbearance
       │
       ▼
 Reporting / Audit (every state change logged)

 Documents ─────▶ note / disclosure / statement (written to data/)
 Notifications ─▶ simulated borrower comms (in-memory)
```

The flow is synchronous: when `POST /api/v1/intake/applications` returns, the
application has already been underwritten and, if approved, originated.

## API surface (all under `/api/v1`)

| Domain        | Endpoint                             | Method |
|---------------|--------------------------------------|--------|
| intake        | `/intake/borrowers`                  | POST   |
| intake        | `/intake/applications`               | POST   |
| intake        | `/intake/applications`               | GET    |
| underwriting  | `/underwriting/decide`               | POST   |
| origination   | `/origination/originate`             | POST   |
| origination   | `/origination/disburse`              | POST   |
| servicing     | `/servicing/payments`                | POST   |
| servicing     | `/servicing/payments/missed`         | POST   |
| servicing     | `/servicing/forbearance`             | POST   |
| servicing     | `/servicing/loans/{loan_id}`         | GET    |
| documents     | `/documents`                         | GET    |
| notifications | `/notifications?borrower_id=...`     | GET    |
| audit         | `/audit`                             | GET    |
| health        | `/health`                            | GET    |

All money values are `Decimal` internally and serialized as **strings** in
JSON (e.g. `"20000.00"`), never as floats.

## Deterministic clock

Time is injectable. `app.clock.set_today(date(...))` pins "today" so tests
and the demo are reproducible; services call `clock.today()` rather than
`date.today()` directly. The CLI demo pins the clock and walks the timeline:
apply → underwrite → disburse → on-time payment → missed payment →
delinquency → forbearance.

## Repo layout

```
app/
  common.py        # shared domain types, money helpers
  clock.py         # injectable deterministic clock
  events.py        # in-process pub/sub event bus
  audit.py         # append-only audit log
  models.py        # pydantic domain models (Borrower, Application, Loan, ...)
  runtime.py       # composition root: builds a fully wired Runtime
  wiring.py        # event subscriptions that drive the end-to-end flow
  intake.py        # borrowers + applications
  underwriting.py  # deterministic synthetic scoring + rules
  origination.py   # loan creation, disbursement, amortization math
  servicing.py     # payment simulation, delinquency buckets, forbearance
  documents.py     # generates note/disclosure/statement text into data/
  notifications.py # simulated borrower comms
  snapshot.py      # optional JSON snapshot persistence under data/
  main.py          # FastAPI app, /api/v1 routes
  run_demo.py      # CLI demo: full timeline, deterministic clock
tests/             # pytest suite (amortization, underwriting, servicing, e2e)
docs/plan.md       # MVP plan
data/              # gitignored; generated synthetic documents
```
