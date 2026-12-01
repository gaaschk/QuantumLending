# Requirements gap analysis

Source: `docs/requirements/us_private_student_loan_lender_requirements.md`
Baseline: `main` at 962525e (MVP + web UI).

Everything stays synthetic. External systems (credit bureaus, OFAC, schools,
NSC, ELM/CommonLine networks, payment rails, bureaus) are **simulated**. This
system models the workflows and controls; it makes no claim of legal
compliance. Day count, grace length, release thresholds, state caps, etc. are
configuration, not hard-coded law.

Status key: **Have** / **Partial** / **Missing**. Owner = workstream below.

## 1. Federal regulatory and disclosure

| Requirement | Today | Gap | Owner |
| --- | --- | --- | --- |
| Reg Z application/solicitation disclosure | Missing | Generate at application with rate range, fees, repayment options | A |
| Approval disclosure + 30-day acceptance window, terms frozen | Missing | Generate on approval, record `accept_by`, reject term changes, expire unaccepted offers | A |
| Final disclosure + 3-business-day right to cancel, no disbursement inside it | Partial (one generic disclosure) | Generate on acceptance, compute business days (skip weekends + federal holidays), block disburse, allow cancel | A |
| HEOA self-certification (COA, EFA, unmet need), signed before consummation | Missing | Capture form, compute unmet need, gate consummation | A |
| ECOA/Reg B adverse action notice with specific reasons; counteroffers | Missing (decline has no notice) | Reason codes from underwriting, notice document, counteroffer path | A |
| FCRA soft vs hard pull | Missing | Pre-qualification (soft) endpoint and hard pull at underwriting, both logged as inquiries | A |
| FCRA monthly furnishing | Missing | Metro 2 export | C |
| GLBA: encryption, access control, privacy notice | Missing | Privacy notice document; role-based access on API; mask SSN/PII in responses and logs; document posture | C |
| BSA/AML: CIP/KYC, OFAC for borrower and co-signer | Missing | Simulated identity + sanctions screen, result gates approval | A |

## 2. Licensing and charter

| Requirement | Today | Gap | Owner |
| --- | --- | --- | --- |
| Program model (direct licensing vs bank partner) | Missing | Config: program model, originating bank, servicer | C |
| State licensing, usury caps, fee limits | Missing | State rule table; block origination in unlicensed states; cap rate/fees | C |
| State borrower bill of rights obligations | Missing | Per-state notice flags hooked to servicing notices | C |

## 3. School certification and disbursement

| Requirement | Today | Gap | Owner |
| --- | --- | --- | --- |
| School eligibility (OPEID / Title IV) | Missing | School registry with OPEID + eligibility flag; reject ineligible | A |
| School certification request; enrollment + amount ≤ COA − EFA | Missing | Certification request/response workflow (simulated school), certified amount may reduce loan | A |
| Multi-tranche disbursement per academic term, paid to school | Partial (single schedule, paid to borrower implicitly) | Term-based tranches, payee = school, each tranche gated by cancel window + certification | A |
| School refund / return of funds when below half-time | Missing | Return-of-funds that reduces principal and reverses interest | B |

## 4. Servicing lifecycle

| Requirement | Today | Gap | Owner |
| --- | --- | --- | --- |
| In-school status, in-school deferment | Missing (amortizes from day one) | Lifecycle states: in_school → grace → repayment | B |
| Grace period 6–9 months; repayment trigger on graduation/withdrawal | Missing (only payment-level "grace" bucket) | Configurable grace; triggered by enrollment change | B |
| In-school repayment plans: full P&I, interest-only, flat $25, full deferral | Missing | Plan on loan; bills accordingly | B |
| Daily simple interest `P × r ÷ 365.25` | Partial | Daily accrual engine, configurable day-count base (default 365.25 per source) | B |
| Capitalization on entering repayment / exiting forbearance | Missing | Capitalization events and ledger entries | B |
| Co-signer: dual notices, release after N consecutive on-time payments + credit check | Missing | Co-signer party, dual notifications, release eligibility tracker | A (capture) / B (servicing) |
| SCRA 6% cap for active duty | Missing | Military status, capped rate period, audit | B |
| TPD and death discharge | Missing | Discharge workflow with documentation states | B |
| Bankruptcy | Missing | Bankruptcy hold flag stops collection activity | B |
| Delinquency and collections: FDCPA, TCPA consent, cure notices | Partial (buckets only) | Contact consent tracking, contact-time rules, cure-notice generation by state | B |
| Forbearance | Partial (placeholder) | Types, limits, capitalization on exit | B |

## 5. Industry integrations (simulated)

| Requirement | Today | Gap | Owner |
| --- | --- | --- | --- |
| CommonLine 5 certification/disbursement exchange | Missing | Simplified CommonLine-style file export/import adapter | C |
| National Student Clearinghouse enrollment feed | Missing | Simulated feed ingest that drives B's lifecycle triggers | C |
| Metro 2 monthly credit reporting | Missing | Metro 2-style base segment export from servicing state | C |

## Workstreams

- **A: Origination compliance.** Disclosures and their timing, self-certification, schools, certification, term tranches to school, adverse action, soft/hard pulls, KYC/OFAC, co-signer on application.
- **B: Servicing lifecycle.** In-school/grace/repayment, repayment plans, daily interest, capitalization, return of funds, co-signer servicing and release, SCRA, discharges, bankruptcy, collections rules, forbearance.
- **C: Integrations, licensing and data protection.** CommonLine, NSC, Metro 2 adapters; state rules and program config; GLBA controls. Starts after A and B merge, because it consumes both.
- **UI:** each workstream extends the web UI for the screens it adds.
