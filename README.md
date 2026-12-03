# Loan Origination & Servicing (LOS) — MVP

A runnable prototype of a US **private student loan** origination and
servicing system, built with FastAPI and synthetic data only.

> **Scope warning:** everything in this repo is **synthetic demo data**.
> There are no real credit checks, no real payment processing, no PII, and
> **no claim of regulatory or compliance readiness**. Documents generated
> under `data/` are explicitly labeled synthetic and are not legal documents.

## Run locally (no Docker)

```bash
# 1. Requirements
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 2. PostgreSQL 13+ (auth/RBAC storage)
#    The app is configured from the DATABASE_URL environment variable; there
#    are no hardcoded credentials. Local dev default (a Postgres.app-style
#    install that trusts your OS user, no password):
createdb quantumlending
#    Run schema migrations:
python -m alembic upgrade head
#    (Set DATABASE_URL to override, e.g.
#     DATABASE_URL=postgresql+psycopg://user:pass@dbhost:5432/quantumlending)

# 3. Bootstrap the first admin using docs/auth-seed-operations.md, then run the API
LOS_AUTH_INSECURE_LOCAL=1 uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
# in another shell, run the end-to-end demo
python -m app.run_demo
```

Open `http://127.0.0.1:8000` for loopback development. For an HTTPS deployment,
leave `LOS_AUTH_INSECURE_LOCAL` unset and set `LOS_AUTH_ORIGIN` to the exact
browser origin (e.g. `https://los.example.com`, no trailing slash). See
[session configuration and API](docs/auth-sessions.md).

The [auth/RBAC schema](docs/auth-design.md) is installed by Alembic; app startup
does not migrate, seed, or create credentials. Set `DATABASE_URL` before
starting the app or running migrations. `python -m alembic current` should report
`0006_lending_state (head)`, and `python -m alembic check` checks for ORM drift.

The web service commits borrowers, applications, loans/payments, document text,
notifications, the lending audit trail, and the demo clock together in PostgreSQL.
The synthetic portfolio is a single JSONB aggregate protected by a row lock;
this is for demo workloads, not a production lending ledger. The web service
does not use shutdown snapshots or generate document files.

The first upgrade from an in-memory release still needs a one-time empty-state
confirmation. Migration cannot recover that release's process memory; preserve
any demo work before restarting. After cutover the updater checks PostgreSQL
readiness instead of requiring empty records. Keep the database backup and
migration approval steps.

## Run with Docker Compose

```bash
docker compose up --build
# API available on http://localhost:8050 (host 8050 -> container 8000)
```

Apply migrations before serving traffic. The standalone CLI demo can still write
synthetic document files to `./data`; the web service uses PostgreSQL.

## Run tests

```bash
pytest -q
```

Tests run against a real PostgreSQL when `DATABASE_URL` is set (they use a
dedicated `quantumlending_test` database whose schema is recreated per
session); without it, the database tests skip with a clear message and the
in-memory suite still passes.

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

## Web UI

The browser UI is served by FastAPI at `/` — no Node build step. Plain
HTML/CSS + vanilla ES modules under `static/`. After starting the loopback API
as shown above, open `http://127.0.0.1:8000/`.

Screens: Dashboard (KPIs, loans by status/bucket, recent activity),
Applications (borrower + application form, decision list), Loans (summary
list), Loan detail (terms, amortization, payments, documents, notifications;
actions: disburse, post payment, record missed, forbearance), and a
filterable Audit log. A persistent banner marks everything as synthetic demo
data, and the header shows the demo clock with «Advance day(s)» controls that
drive delinquency over time.

Design notes: `docs/ui-design.md`. The UI talks to the same `/api/v1`
endpoints; money displays as USD with amounts coming from string fields.

## API surface (all under `/api/v1`)

| Domain        | Endpoint                             | Method |
|---------------|--------------------------------------|--------|
| auth          | `/auth/login`                        | POST   |
| auth          | `/auth/me`                           | GET    |
| auth          | `/auth/logout`                       | POST   |
| auth          | `/auth/accept-invitation`            | POST   |
| staff         | `/admin/users`                       | GET    |
| staff         | `/admin/invitations`                 | POST   |
| staff         | `/admin/users/{user_id}`             | PATCH  |
| intake        | `/intake/borrowers`                  | POST   |
| intake        | `/intake/borrowers`                  | GET    |
| intake        | `/intake/applications`               | POST   |
| intake        | `/intake/applications`               | GET    |
| underwriting  | `/underwriting/decide`               | POST   |
| origination   | `/origination/originate`             | POST   |
| origination   | `/origination/disburse`              | POST   |
| servicing     | `/servicing/payments`                | POST   |
| servicing     | `/servicing/payments/missed`         | POST   |
| servicing     | `/servicing/forbearance`             | POST   |
| servicing     | `/servicing/loans/{loan_id}`         | GET    |
| servicing     | `/servicing/loans`                   | GET    |
| documents     | `/documents`                         | GET    |
| notifications | `/notifications?borrower_id=...`     | GET    |
| audit         | `/audit`                             | GET    |
| clock         | `/clock`                             | GET    |
| clock         | `/clock/advance`                     | POST   |
| portfolio     | `/portfolio/summary`                 | GET    |
| health        | `/health`                            | GET    |

Public `/api/v1/health` reports only status and `"db": "ok" | "error"` from a `SELECT 1`; a
down database never fails the endpoint.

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
  db.py            # PostgreSQL foundation: engine, session, health probe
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
alembic/           # migration pipeline (alembic.ini at repo root)
                   # baseline marker followed by auth/RBAC tables
static/            # browser UI (vanilla HTML/CSS/ES modules, served at /)
tests/             # pytest suite (amortization, underwriting, servicing, e2e)
docs/plan.md       # MVP plan
docs/ui-design.md  # web UI design document
data/              # gitignored; generated synthetic documents
```
