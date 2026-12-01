# LOS Web UI — Design Document

*Date: 2026-12-01*

## 1  Goals

* Provide a browser UI that demonstrates the full synthetic loan life-cycle without requiring a JS build tool-chain.
* Keep Docker Compose and the Python-only dependency list untouched — no Node.js, no bundler.
* Serve static assets directly from FastAPI (`StaticFiles`) at the root path `/`, leaving `/api/v1/*` as the JSON API.
* Use **plain HTML + vanilla ES-module JavaScript** and one shared `styles.css`; at most four JS modules (one per screen cluster).
* Make the UI **data-driven**: call the existing JSON endpoints, show money/‐dates nicely, and react to user actions by POSTing to the same API.
* Always display **“Synthetic demo data — not a real lender”** and today’s demo clock value in a fixed banner.

## 2  Information architecture & navigation

```
┌───────────────────────── Header ──────────────────────────┐
│  Demo banner · Clock (2026-01-15) [« –1d] [+1d »]         │
├── Navbar ───────────────┬────────────────────────────────┤
│  Dashboard  Applications  Loans  Audit Log               │
└─────────────────────────┴────────────────────────────────┘
```

* **Header** – fixed at the top, contains:
  * Persistent orange banner “Synthetic demo data …”.
  * Current demo date from `GET /api/v1/clock`.
  * Small “Advance day(s)” control (`POST /api/v1/clock/advance {days}`) with «–1, +1, +30» shortcuts.
* **Side-free top nav** with four links.
* **Content area** below the header fills the viewport; each screen is its own HTML partial loaded by the router (simple `hash` routing).

## 3  Screens & behaviour

### 3.1  Dashboard

| Component                     | Data source | Behaviour |
| ----------------------------- | ----------- | --------- |
| KPIs (borrowers, apps, loans) | `GET /api/v1/health` | Refresh every 5 s. |
| Loans by status pie/bar       | client-aggregated from `GET /api/v1/servicing/loans` |
| Loans by delinquency bucket   | idem |
| Recent events (table)         | last 25 from `GET /api/v1/audit` (sorted desc) |
| “New application” CTA         | `<a href="#applications">` |

### 3.2  Applications

* **Form** (top collapsible) ► fields: borrower first/last/email/dob, credit score, income, requested amount, term.
  * `POST /api/v1/intake/borrowers` then `POST /api/v1/intake/applications`.
* **Table** lists latest 50 applications (`GET /api/v1/intake/applications` – server side returns all, filter client-side):
  * Columns: borrower name, amount, term, status, decision/rate, risk band.
  * Row click opens **Loan detail** when status = originated.

### 3.3  Loan detail

* Data: `GET /api/v1/servicing/loans/{loan_id}`
* **Tabs**
  * *Overview* – terms, balance, bucket, forbearance, next payment.
  * *Amortization* – table lines.
  * *Payments* – payment history, buttons **“Post payment”** & **“Record missed”**.
  * *Documents* – list from `GET /api/v1/documents?loan_id=…` (download links).
  * *Notifications* – list from `GET /api/v1/notifications?borrower_id=…`.
* **Actions bar** (visible on Overview tab)
  * Disburse (if any scheduled) → `POST /api/v1/origination/disburse`.
  * Forbearance (modal pick date) → `POST /api/v1/servicing/forbearance`.

### 3.4  Audit log

* Filter bar: text search + actor dropdown.
* Table shows 100 newest events; polling every 10 s.

### 3.5  Loans list

* Simple table from `GET /api/v1/servicing/loans`: borrower name, amount, balance, status, delinquency bucket, next payment.
* Row click navigates to the **Loan detail** screen. Polling every 5 s so the dashboard and loans list stay in sync.

## 4  Frontend file breakdown

```
static/
  index.html        – shell, navbar, banner, clock controls, JS loader
  styles.css        – pure CSS (≈200 lines)
  app.js            – top-level router & helpers (fetch wrapper, money fmt)
  dashboard.js      – renderDashboard()
  applications.js   – renderApplications()
  loan.js           – renderLoan(id)
  audit.js          – renderAudit()
```

Each module exports a `render(container)` function; `app.js` swaps content on `hashchange` events. No build step ⇒ ES modules directly via `<script type="module" src="…">`.

## 5  Backend additions

1. **List borrowers**  `GET /api/v1/intake/borrowers` → `[BorrowerSummary]` (id, first name, last name, email, credit score).
2. **List loans**  `GET /api/v1/servicing/loans` → `[LoanSummary]` (id, borrower id/name, status, bucket, balance, next payment date).
3. **Clock service**
   * `GET /api/v1/clock` → `{"today": "YYYY-MM-DD"}`
   * `POST /api/v1/clock/advance {"days": N}` → returns new today.
4. **Snapshot timing** – the loader already runs on startup; ensure `save_snapshot` only runs inside FastAPI lifespan shutdown (already refactored). Add unit test verifying file timestamp updated *after* server shutdown hook.

## 6  Testing plan

* Extend pytest suite:
  * `tests/test_api_clock.py` – GET today, advance 3 days, verify advance.
  * `tests/test_api_lists.py` – create borrower + app ⇒ originate ⇒ list borrowers & loans endpoints return objects.
  * `tests/test_snapshot.py` – spin up mini app, call lifespan shutdown, assert snapshot file exists.
* Existing 18 tests must stay green.

## 7  Accessibility & UX notes

* Use semantic HTML elements (`<main>`, `<nav>`, `<header>`).
* High-contrast colour palette matching the orange banner.
* Table rows keyboard-focusable; buttons have `aria-label`.

## 8  Risks / trade-offs

* No pagination on the tables; acceptable for the synthetic demo scale (<100 rows).
* Synchronous API design means a heavy action blocks until all event handlers run — acceptable for demo but noted for production.
* Vanilla JS → faster to ship, no tooling, but no reactive diffing; DOM redraw is naïve.

---
*End of design document*
