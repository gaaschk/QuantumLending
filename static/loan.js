// Loan detail: terms, disbursements, amortization, payments, documents,
// notifications; actions: disburse, post payment, miss payment, forbearance.

import { money, badge, escapeHtml, toast, fmtDate, pollScreen } from "./app.js";

export async function renderLoanDetail(app, api, loanId) {
  app.innerHTML = `
    <p><a href="#loans" class="small muted">← Back to loans</a></p>
    <h1>Loan <span class="muted small">${escapeHtml(loanId)}</span></h1>
    <div id="loan-status" class="muted small" aria-live="polite"></div>

    <div class="section" id="loan-overview"></div>

    <div id="loan-actions" class="section" hidden>
      <h2>Actions</h2>
      <div class="actions-bar">
        <button id="act-disburse" class="btn btn-primary">Disburse</button>
        <label>Post payment
          <span style="display:inline-flex;gap:8px;align-items:center;margin-left:6px">
            <input id="pay-amount" type="number" step="0.01" min="1" style="width:110px" value="">
            <button id="act-pay" class="btn">Post</button>
          </span>
        </label>
        <button id="act-miss" class="btn btn-danger">Record missed payment</button>
        <label>Forbearance until
          <span style="display:inline-flex;gap:8px;align-items:center;margin-left:6px">
            <input id="fb-until" type="date">
            <button id="act-fb" class="btn">Place</button>
          </span>
        </label>
      </div>
    </div>

    <div class="section">
      <div class="tabs" role="tablist">
        <button data-tab="amortization" class="tab-btn active">Amortization</button>
        <button data-tab="payments" class="tab-btn">Payments</button>
        <button data-tab="documents" class="tab-btn">Documents</button>
        <button data-tab="notifications" class="tab-btn">Notifications</button>
      </div>
      <div id="loan-tab" class="table-wrap"></div>
    </div>
  `;

  const statusEl = document.getElementById("loan-status");
  const overviewEl = document.getElementById("loan-overview");
  const actionsEl = document.getElementById("loan-actions");
  const tabEl = document.getElementById("loan-tab");
  let loan = await api(`/servicing/loans/${encodeURIComponent(loanId)}`);

  // --- overview ---
  const renderOverview = (l) => {
    const rows = [
      ["Status", badge(l.status)],
      ["Delinquency bucket", `${badge(l.delinquency_bucket)} · ${l.delinquency_days ?? 0} days past due`],
      ["Amount", money(l.amount)],
      ["Balance", money(l.balance)],
      ["APR", l.rate_percent ? `${l.rate_percent}%` : "—"],
      ["Term", `${l.term_months} months`],
      ["Monthly payment", money(l.monthly_payment)],
      ["Disbursed on", fmtDate(l.disbursed_on)],
      ["Maturity", fmtDate(l.maturity_date)],
      ["Next payment due", fmtDate(l.next_payment_date)],
      ["Forbearance until", l.forbearance_until ? fmtDate(l.forbearance_until) : "—"],
    ];
    overviewEl.innerHTML = `
      <h2>Terms</h2>
      <div class="kpi-grid" style="grid-template-columns:repeat(auto-fit,minmax(180px,1fr))">
        ${rows.map(([k, v]) => `<div class="kpi"><div class="lbl">${k}</div><div>${v}</div></div>`).join("")}
      </div>
      <h3>Disbursements</h3>
      <div class="table-wrap"><table id="tbl-disb"></table></div>`;

    const disbTbl = document.getElementById("tbl-disb");
    disbTbl.innerHTML = l.disbursements?.length
      ? `<thead><tr><th>ID</th><th>Date</th><th class="money">Amount</th><th>Status</th><th>Paid on</th></tr></thead>
         <tbody>${l.disbursements
           .map(
             (d) => `<tr>
               <td class="small">${escapeHtml(d.id)}</td>
               <td>${fmtDate(d.date)}</td>
               <td class="money">${money(d.amount)}</td>
               <td>${badge(d.status)}</td>
               <td>${fmtDate(d.paid_on)}</td>
             </tr>`,
           )
           .join("")}</tbody>`
      : '<tbody><tr><td class="empty">No disbursements</td></tr></tbody>';

    // actions availability
    const hasScheduled = (l.disbursements ?? []).some((d) => d.status === "scheduled");
    document.getElementById("act-disburse").disabled = !hasScheduled;
    const payAmount = document.getElementById("pay-amount");
    if (!payAmount.value) payAmount.value = l.monthly_payment;
    if (!document.getElementById("fb-until").value) {
      // default forbearance until +90 days from next payment date
      const base = l.next_payment_date || l.disbursed_on || new Date().toISOString().slice(0, 10);
      const d = new Date(`${base}T00:00:00`);
      d.setDate(d.getDate() + 90);
      document.getElementById("fb-until").value = d.toISOString().slice(0, 10);
    }
  };

  renderOverview(loan);

  // --- actions ---
  const act = async (path, payload, message) => {
    try {
      const res = await api(path, { method: "POST", body: payload });
      toast(message);
      loan = res.loan_id ? await api(`/servicing/loans/${encodeURIComponent(loanId)}`) : res;
      renderOverview(loan);
      await refreshTab(activeTab);
    } catch (err) {
      if (app.isConnected) toast(err.message, true);
    }
  };

  document.getElementById("act-disburse").addEventListener("click", () =>
    act("/origination/disburse", { loan_id: loanId }, "Loan disbursed"),
  );
  document.getElementById("act-pay").addEventListener("click", () => {
    const amount = document.getElementById("pay-amount").value;
    if (!amount) return toast("Enter a payment amount", true);
    act("/servicing/payments", { loan_id: loanId, amount }, "Payment posted");
  });
  document.getElementById("act-miss").addEventListener("click", () =>
    act("/servicing/payments/missed", { loan_id: loanId }, "Missed payment recorded"),
  );
  document.getElementById("act-fb").addEventListener("click", () => {
    const until = document.getElementById("fb-until").value;
    if (!until) return toast("Pick a forbearance end date", true);
    act("/servicing/forbearance", { loan_id: loanId, until }, "Forbearance placed");
  });

  // --- tabs ---
  let activeTab = "amortization";
  const tabs = document.querySelectorAll(".tab-btn");
  tabs.forEach((btn) => {
    btn.addEventListener("click", () => {
      tabs.forEach((b) => b.classList.toggle("active", b === btn));
      activeTab = btn.dataset.tab;
      refreshTab(activeTab).catch((err) => {
        if (app.isConnected) toast(err.message, true);
      });
    });
  });

  const refreshTab = async (name) => {
    loan = await api(`/servicing/loans/${encodeURIComponent(loanId)}`);
    switch (name) {
      case "amortization":
        tabEl.innerHTML = loan.amortization?.length
          ? `<table><thead><tr><th class="num-cell">#</th><th>Date</th>
               <th class="money">Payment</th><th class="money">Principal</th>
               <th class="money">Interest</th><th class="money">Balance</th></tr></thead>
             <tbody>${loan.amortization
               .map(
                 (a) => `<tr>
                   <td class="num-cell">${a.period}</td>
                   <td>${fmtDate(a.date)}</td>
                   <td class="money">${money(a.payment)}</td>
                   <td class="money">${money(a.principal)}</td>
                   <td class="money">${money(a.interest)}</td>
                   <td class="money">${money(a.balance)}</td>
                 </tr>`,
               )
               .join("")}</tbody></table>`
          : '<p class="empty">No amortization schedule</p>';
        break;
      case "payments": {
        const payments = [...(loan.payments ?? [])].reverse();
        tabEl.innerHTML = payments.length
          ? `<table><thead><tr><th>Date</th><th class="money">Amount</th>
               <th class="money">Principal</th><th class="money">Interest</th><th class="money">Fees</th><th>Status</th></tr></thead>
             <tbody>${payments
               .map(
                 (p) => `<tr>
                   <td>${fmtDate(p.date)}</td>
                   <td class="money">${money(p.amount)}</td>
                   <td class="money">${money(p.principal)}</td>
                   <td class="money">${money(p.interest)}</td>
                   <td class="money">${p.fees == null ? "Not tracked" : money(p.fees)}</td>
                   <td>${badge(p.status)}</td>
                 </tr>`,
               )
               .join("")}</tbody></table>`
          : '<p class="empty">No payments yet</p>';
        break;
      }
      case "documents": {
        const docs = await api(`/documents?loan_id=${encodeURIComponent(loanId)}`);
        tabEl.innerHTML = docs.length
          ? `<table><thead><tr><th>ID</th><th>Kind</th><th>Generated</th><th>Content</th></tr></thead>
             <tbody>${docs
               .map(
                 (d) => `<tr>
                   <td class="small">${escapeHtml(d.id)}</td>
                   <td>${badge(d.kind)}</td>
                   <td>${fmtDate(d.created_at)}</td>
                   <td class="small muted">${escapeHtml(d.content).slice(0, 160)}</td>
                 </tr>`,
               )
               .join("")}</tbody></table>`
          : '<p class="empty">No documents yet — originate creates note + disclosure</p>';
        break;
      }
      case "notifications": {
        const notes = await api(`/notifications?borrower_id=${encodeURIComponent(loan.borrower_id)}`);
        tabEl.innerHTML = notes.length
          ? `<table><thead><tr><th>Date</th><th>Kind</th><th>Subject</th><th>Body</th></tr></thead>
             <tbody>${notes
               .map(
                 (n) => `<tr>
                   <td>${fmtDate(n.sent_at)}</td>
                   <td>${badge(n.kind)}</td>
                   <td>${escapeHtml(n.subject)}</td>
                   <td class="small muted">${escapeHtml(n.body)}</td>
                 </tr>`,
               )
               .join("")}</tbody></table>`
          : '<p class="empty">No notifications</p>';
        break;
      }
    }
  };

  await refreshTab(activeTab);

  // live refresh every 5 s
  pollScreen(app, async () => {
    loan = await api(`/servicing/loans/${encodeURIComponent(loanId)}`);
    renderOverview(loan);
    await refreshTab(activeTab);
  }, 5000);
}
