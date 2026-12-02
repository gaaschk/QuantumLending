// Applications: create borrower + application, list with decisions.

import { escapeHtml, money, badge, toast } from "./app.js";

export async function renderApplications(app, api) {
  app.innerHTML = `
    <h1>Applications</h1>
    <p class="muted small">Create a synthetic borrower and submit a loan application. Underwriting and origination run automatically on submission.</p>

    <div class="section">
      <h2>New borrower + application</h2>
      <form id="app-form" class="form-grid">
        <div>
          <label for="f-first">First name</label>
          <input id="f-first" name="first_name" value="Jordan" required>
        </div>
        <div>
          <label for="f-last">Last name</label>
          <input id="f-last" name="last_name" value="Demo" required>
        </div>
        <div>
          <label for="f-email">Email</label>
          <input id="f-email" name="email" value="jordan.demo@example.com" required>
        </div>
        <div>
          <label for="f-dob">Date of birth</label>
          <input id="f-dob" name="dob" type="date" value="2004-06-15" required>
        </div>
        <div>
          <label for="f-score">Credit score (synthetic)</label>
          <input id="f-score" name="credit_score" type="number" min="300" max="850" value="730" required>
        </div>
        <div>
          <label for="f-income">Annual income ($)</label>
          <input id="f-income" name="annual_income" value="52000.00" required>
        </div>
        <div>
          <label for="f-amount">Requested amount ($)</label>
          <input id="f-amount" name="amount" value="20000.00" required>
        </div>
        <div>
          <label for="f-term">Term (months)</label>
          <input id="f-term" name="term_months" type="number" min="12" max="240" value="60" required>
        </div>
        <div class="form-actions" style="grid-column:1/-1">
          <button type="submit" class="btn btn-primary" id="app-submit">Submit application</button>
          <button type="button" class="btn" id="app-reset">Reset form</button>
        </div>
      </form>
      <div id="app-form-status" class="muted small" aria-live="polite"></div>
    </div>

    <div class="section">
      <h2>Application list <a class="small muted" href="#audit">(refresh — see audit)</a></h2>
      <div class="table-wrap"><table id="tbl-apps"></table></div>
    </div>
  `;

  const statusEl = document.getElementById("app-form-status");
  const form = document.getElementById("app-form");

  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const submitBtn = document.getElementById("app-submit");
    submitBtn.disabled = true;
    statusEl.textContent = "Creating borrower…";
    try {
      const fd = new FormData(form);
      const borrower = await api("/intake/borrowers", {
        method: "POST",
        body: {
          first_name: fd.get("first_name"),
          last_name: fd.get("last_name"),
          email: fd.get("email"),
          dob: fd.get("dob"),
          credit_score: Number.parseInt(fd.get("credit_score"), 10),
          annual_income: fd.get("annual_income"),
        },
      });
      const application = await api("/intake/applications", {
        method: "POST",
        body: {
          borrower_id: borrower.id,
          amount: fd.get("amount"),
          term_months: Number.parseInt(fd.get("term_months"), 10),
        },
      });
      statusEl.textContent = "";
      toast(`Application ${application.id} submitted — decision: ${application.decision}`);
      await renderApplications(app, api); // re-render to show the new row
    } catch (err) {
      statusEl.textContent = "";
      if (app.isConnected) toast(err.message, true);
    } finally {
      submitBtn.disabled = false;
    }
  });

  document.getElementById("app-reset").addEventListener("click", () => form.reset());

  await loadApplications(app, api);
  bindApplicationRows(app);
}

async function loadApplications(app, api) {
  const [applications, borrowers, loans] = await Promise.all([
    api("/intake/applications"),
    api("/intake/borrowers"),
    api("/servicing/loans"),
  ]);
  const byId = new Map(borrowers.map((b) => [b.id, b]));
  const loanForApp = new Map(loans.map((l) => [l.application_id, l.id]));
  const tbl = app.querySelector("#tbl-apps");
  if (!applications.length) {
    tbl.innerHTML = '<tbody><tr><td class="empty">No applications yet</td></tr></tbody>';
    return;
  }
  const rows = [...applications]
    .sort((a, b) => (a.submitted_on < b.submitted_on ? 1 : -1))
    .slice(0, 50)
    .map((a) => {
      const borrower = byId.get(a.borrower_id);
      const name = borrower ? `${borrower.first_name} ${borrower.last_name}` : a.borrower_id;
      const loanId = loanForApp.get(a.id);
      return `<tr class="clickable" data-app-id="${a.id}">
        <td>${escapeHtml(a.id)}</td>
        <td>${escapeHtml(name)}</td>
        <td class="money">${money(a.amount)}</td>
        <td class="num-cell">${a.term_months}</td>
        <td>${badge(a.status)}</td>
        <td>${a.decision ? badge(a.decision) : "—"}</td>
        <td>${a.risk_band ? badge(a.risk_band) : "—"}</td>
        <td>${a.rate_percent != null ? a.rate_percent + "%" : "—"}</td>
        <td class="small">${loanId ? `→ <a href="#loan/${loanId}">loan</a>` : "—"}</td>
      </tr>`;
    })
    .join("");
  tbl.innerHTML = `<thead><tr>
    <th>ID</th><th>Borrower</th><th class="money">Amount</th><th class="num-cell">Term</th>
    <th>Status</th><th>Decision</th><th>Band</th><th>Rate</th><th>Loan</th>
  </tr></thead><tbody>${rows}</tbody>`;
}

// Called after render, binds row clicks.
function bindApplicationRows(app) {
  app.querySelectorAll("#tbl-apps tr.clickable").forEach((tr) => {
    tr.addEventListener("click", () => {
      const loanId = tr.querySelector("a[href^='#loan/']");
      if (loanId) window.location.hash = loanId.getAttribute("href");
    });
  });
}
