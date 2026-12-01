// Loans list: summary table linking to loan detail.

import { api, money, badge, escapeHtml, fmtDate } from "./app.js";

export async function renderLoansList(app) {
  app.innerHTML = `
    <h1>Loans</h1>
    <p class="muted small">All loans on synthetic data. Select a row to open loan detail.</p>
    <div class="section">
      <div class="table-wrap"><table id="tbl-loans"></table></div>
    </div>
  `;

  const refresh = async () => {
    const loans = await api("/servicing/loans");
    const tbl = document.getElementById("tbl-loans");
    if (!tbl) return;
    if (!loans.length) {
      tbl.innerHTML = '<tbody><tr><td class="empty">No loans yet — create and originate an application.</td></tr></tbody>';
      return;
    }
    const rows = loans
      .map(
        (l) => `<tr class="clickable" data-loan-id="${l.id}">
          <td>${escapeHtml(l.id)}</td>
          <td>${escapeHtml(l.borrower_name || l.borrower_id)}</td>
          <td class="money">${money(l.amount)}</td>
          <td class="money">${money(l.balance)}</td>
          <td>${badge(l.status)}</td>
          <td>${badge(l.delinquency_bucket)}</td>
          <td class="small">${l.delinquency_days ?? 0} days</td>
          <td>${fmtDate(l.next_payment_date)}</td>
          <td class="money">${money(l.monthly_payment)}</td>
        </tr>`,
      )
      .join("");
    tbl.innerHTML = `<thead><tr>
      <th>ID</th><th>Borrower</th><th class="money">Amount</th><th class="money">Balance</th>
      <th>Status</th><th>Bucket</th><th class="num-cell">Days late</th><th>Next payment</th><th class="money">Monthly</th>
    </tr></thead><tbody>${rows}</tbody>`;

    tbl.querySelectorAll("tr.clickable").forEach((tr) => {
      tr.addEventListener("click", () => {
        window.location.hash = `#loan/${tr.dataset.loanId}`;
      });
    });
  };

  await refresh();
  const timer = setInterval(refresh, 5000);
  app.dataset.timer = timer;
}
