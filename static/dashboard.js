// Dashboard: portfolio counts, loans by status / bucket, recent activity.

import { money, badge, escapeHtml, fmtDate, pollScreen } from "./app.js";
import { formatAuditEntryDetail } from "./audit.js";

export async function renderDashboard(app, api) {
  app.innerHTML = `
    <h1>Dashboard</h1>
    <p class="muted small">Portfolio overview on synthetic demo data. Refreshes every 5 seconds.</p>

    <div class="section">
      <div class="kpi-grid">
        <div class="kpi"><div class="num" id="kpi-borrowers">—</div><div class="lbl">Borrowers</div></div>
        <div class="kpi"><div class="num" id="kpi-applications">—</div><div class="lbl">Applications</div></div>
        <div class="kpi"><div class="num" id="kpi-loans">—</div><div class="lbl">Loans</div></div>
        <div class="kpi"><div class="num" id="kpi-volume">—</div><div class="lbl">Originated volume</div></div>
        <div class="kpi"><div class="num" id="kpi-balance">—</div><div class="lbl">Outstanding balance</div></div>
      </div>
    </div>

    <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:18px">
      <div class="section">
        <h2>Loans by status</h2>
        <div class="table-wrap"><table id="tbl-status"></table></div>
      </div>
      <div class="section">
        <h2>Loans by delinquency bucket</h2>
        <div class="table-wrap"><table id="tbl-bucket"></table></div>
      </div>
    </div>

    <div class="section">
      <h2>Recent activity <a class="small muted" href="#audit">(full audit log)</a></h2>
      <div class="table-wrap"><table id="tbl-activity"></table></div>
    </div>
  `;

  const refresh = async () => {
    const [summary, loans, audit] = await Promise.all([
      api("/portfolio/summary"),
      api("/servicing/loans"),
      api("/audit"),
    ]);
    app.querySelector("#kpi-borrowers").textContent = summary.borrowers;
    app.querySelector("#kpi-applications").textContent = summary.applications;
    app.querySelector("#kpi-loans").textContent = summary.loans;

    const volume = loans
      .map((l) => Number.parseFloat(l.amount))
      .filter((n) => Number.isFinite(n))
      .reduce((a, b) => a + b, 0);
    const balance = loans
      .map((l) => Number.parseFloat(l.balance))
      .filter((n) => Number.isFinite(n))
      .reduce((a, b) => a + b, 0);
    app.querySelector("#kpi-volume").textContent = money(volume);
    app.querySelector("#kpi-balance").textContent = money(balance);

    renderCountTable("tbl-status", loans, (l) => l.status);
    renderCountTable("tbl-bucket", loans, (l) => l.delinquency_bucket);

    const recent = [...audit].reverse().slice(0, 25);
    const activityTbl = app.querySelector("#tbl-activity");
    activityTbl.innerHTML = recent.length
      ? `<thead><tr><th>Date</th><th>Actor</th><th>Action</th><th>Subject</th><th>Detail</th></tr></thead>
         <tbody>${recent
           .map(
             (e) => `<tr>
               <td>${fmtDate(e.ts)}</td>
               <td>${escapeHtml(e.actor)}</td>
               <td>${escapeHtml(e.action)}</td>
               <td class="small">${escapeHtml(e.subject_type)} ${escapeHtml(e.subject_id)}</td>
               <td class="small muted">${escapeHtml(formatAuditEntryDetail(e))}</td>
             </tr>`,
           )
           .join("")}</tbody>`
      : '<tbody><tr><td class="empty">No activity yet</td></tr></tbody>';
  };

  function renderCountTable(id, loans, keyFn) {
    const counts = {};
    for (const loan of loans) {
      const key = keyFn(loan) || "unknown";
      counts[key] = (counts[key] || 0) + 1;
    }
    const rows = Object.entries(counts)
      .sort((a, b) => b[1] - a[1])
      .map(
        ([key, count]) =>
          `<tr><td>${badge(key)}</td><td class="num-cell">${count}</td></tr>`,
      )
      .join("");
    app.querySelector(`#${id}`).innerHTML =
      `<thead><tr><th>Bucket</th><th class="num-cell">Count</th></tr></thead><tbody>${rows || '<tr><td class="empty" colspan="2">No loans</td></tr>'}</tbody>`;
  }

  await refresh();
  pollScreen(app, refresh, 5000);
}
