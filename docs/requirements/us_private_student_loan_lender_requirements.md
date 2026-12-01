# U.S. Private Student Loan Origination & Servicing System Requirements

To originate and service private student loans in the United States, a lender’s system must comply with **federal consumer protection laws, state licensing frameworks, school certification protocols, and specialized servicing standards**. Unlike standard personal loans, private education loans carry unique disclosure timing rules, school-intermediated disbursement workflows, and strict bankruptcy discharge protections.

---

## 1. Federal Regulatory & Disclosure Requirements

Origination systems must enforce strict, multi-stage compliance workflows before funds can be disbursed:

* **Truth in Lending Act (TILA) & Regulation Z (Subpart F):** Private education loans require three distinct, standardized disclosures rather than a single closing disclosure:
  1. **Application and Solicitation Disclosure:** Provided at the time of application, detailing interest rate ranges, fees, and repayment options.
  2. **Approval Disclosure:** Provided upon loan approval, locking in the borrower's specific rate, fees, and estimated total cost. The borrower has a **30-calendar-day acceptance window** during which the lender cannot change the terms (except for rate index fluctuations on variable loans).
  3. **Final Disclosure:** Sent after the borrower accepts the loan and before disbursement. This triggers a mandatory **3-business-day right-to-cancel period** during which no funds can be disbursed.
* **Self-Certification Form:** Under the Higher Education Opportunity Act (HEOA), lenders must obtain a signed **Private Education Loan Applicant Self-Certification Form** from the borrower before consummating the loan. The system must capture the student’s Cost of Attendance (COA), Estimated Financial Assistance (EFA), and the resulting unmet need.
* **Equal Credit Opportunity Act (ECOA) & Regulation B:** Underwriting engines must apply non-discriminatory credit criteria and generate compliant **Adverse Action Notices** detailing specific reasons for credit denials or counteroffers.
* **Fair Credit Reporting Act (FCRA):** Governs soft-pull pre-qualification inquiries, hard-pull underwriting inquiries, and accurate monthly furnishing of tradeline data to credit bureaus.
* **Gramm-Leach-Bliley Act (GLBA):** Requires strict data encryption, access controls, and privacy notices to protect nonpublic personal financial information.
* **Bank Secrecy Act (BSA) / Anti-Money Laundering (AML):** Requires Customer Identification Program (CIP) checks, Know Your Customer (KYC) verification, and OFAC sanctions screening for both primary borrowers and co-signers.

---

## 2. Licensing & Charter Architecture

How your system originates loans dictates your state-by-state regulatory footprint:

* **Direct State Licensing:** Non-bank lenders must obtain **consumer lending, student loan lender, and student loan servicer licenses** in nearly every state where borrowers reside, subject to state-specific usury caps and fee restrictions.
* **Bank Partnership (Rent-a-Charter) Model:** Many fintech lenders partner with an FDIC-insured bank to originate the loans—allowing interest rate exportation across state lines—while the platform acts as the program manager and servicer. Even in this model, many states still require **student loan servicer licenses** and compliance with state-level Student Loan Borrower Bills of Rights.

---

## 3. School Certification & Disbursement Workflows

Private student loans cannot simply be ACH-transferred to a borrower’s bank account; your system must integrate with higher education institutions:

* **School Eligibility & Title IV Verification:** Systems typically cross-reference the Department of Education's OPEID database to verify institutional accreditation and eligibility.
* **School Certification Integration:** After credit approval, the system must send a certification request to the school’s financial aid office (typically via **ELM Resources**, **CommonLine** network protocols, or a custom school portal). The school verifies enrollment status and confirms that the loan amount does not exceed `COA - EFA`.
* **Scheduled Multi-Tranche Disbursements:** Schools dictate exact disbursement dates tied to academic terms (e.g., Fall/Spring splits). Funds must be sent directly to the school’s bursar/financial aid office via EFT/ACH, and your system must support **school refund/return-of-funds workflows** if a student drops below half-time enrollment.

---

## 4. Servicing, Accounting & Lifecycle Requirements

The servicing engine must handle multi-year academic lifecycles rather than immediate amortization:

| Lifecycle Phase / Feature | System & Compliance Requirements |
| :--- | :--- |
| **In-School & Grace Period Tracking** | Track academic status (typically via National Student Clearinghouse data feeds) to manage in-school deferment, 6-to-9-month grace periods, and repayment triggers upon graduation or withdrawal. |
| **Repayment Plan Options** | Support multiple in-school payment structures: full principal & interest, interest-only, flat fixed payments (e.g., $25/month), and full deferral. |
| **Interest Accrual & Capitalization** | Daily simple interest calculation (`Principal × Rate ÷ 365.25`) with compliant rules governing when accrued interest capitalizes (e.g., upon entering repayment or exiting forbearance). |
| **Co-Signer Management** | Dual-party portal access, dual notices for delinquency/billing, and automated tracking for **co-signer release** eligibility (e.g., after 12–48 consecutive on-time payments and a credit/income check). |
| **Special Protections (SCRA & Disability)** | Automated interest rate caps (6%) for active-duty military under the **Servicemembers Civil Relief Act (SCRA)**, plus workflows for Total and Permanent Disability (TPD) and death discharges. |
| **Delinquency & Collections** | Compliance with FDCPA (if third-party), TCPA (for automated calls/texts), CFPB servicing rules, and state-specific cure notices. |

---

## 5. Key Industry Standards & Integrations to Plan For

If you are architecting this system from scratch, plan around these core ecosystem integrations:

* **CommonLine 5:** The standard XML/flat-file data format used between lenders, servicers, and university financial aid software (like Banner, PeopleSoft, and PowerFAIDS) for certification and disbursement.
* **National Student Clearinghouse (NSC):** Automated enrollment verification feeds to detect when students drop below half-time or graduate.
* **Metro 2 Format:** Standard data reporting schema for monthly credit bureau reporting.
