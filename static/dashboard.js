// Dashboard: portfolio counts, loans by status / bucket, recent activity.

import { api, money, badge, escapeHtml, fmtDate } from "./app.js";

export async function renderDashboard(app) {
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
    try {
      const [health, loans, audit] = await Promise.all([
        api("/health"),
        api("/servicing/loans"),
        api("/audit"),
      ]);
      document.getElementById("kpi-borrowers").textContent = health.borrowers;
      document.getElementById("kpi-applications").textContent = health.applications;
      document.getElementById("kpi-loans").textContent = health.loans;

      const volume = loans
        .map((l) => Number.parseFloat(l.amount))
        .filter((n) => Number.isFinite(n))
        .reduce((a, b) => a + b, 0);
      const balance = loans
        .map((l) => Number.parseFloat(l.balance))
        .filter((n) => Number.isFinite(n))
        .reduce((a, b) => a + b, 0);
      document.getElementById("kpi-volume").textContent = money(volume);
      document.getElementById("kpi-balance").textContent = money(balance);

      renderCountTable("tbl-status", loans, (l) => l.status);
      renderCountTable("tbl-bucket", loans, (l) => l.delinquency_bucket);

      const recent = [...audit].reverse().slice(0, 25);
      const activityTbl = document.getElementById("tbl-activity");
      activityTbl.innerHTML = recent.length
        ? `<thead><tr><th>Date</th><th>Actor</th><th>Action</th><th>Subject</th><th>Detail</th></tr></thead>
           <tbody>${recent
             .map(
               (e) => `<tr>
                 <td>${fmtDate(e.ts)}</td>
                 <td>${escapeHtml(e.actor)}</td>
                 <td>${escapeHtml(e.action)}</td>
                 <td class="small">${escapeHtml(e.subject_type)} ${escapeHtml(e.subject_id)}</td>
                 <td class="small muted">${escapeHtml(JSON.stringify(e.detail || {}))}</td>
               </tr>`,
             )
             .join("")}</tbody>`
        : '<tbody><tr><td class="empty">No activity yet</td></tr></tbody>';
    } catch (err) {
      // silent on transient errors; next poll retries
    }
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
    document.getElementById(id).innerHTML =
      `<thead><tr><th>Bucket</th><th class="num-cell">Count</th></tr></thead><tbody>${rows || '<tr><td class="empty" colspan="2">No loans</td></tr>'}</tbody>`;
  }

  await refresh();
  const timer = setInterval(refresh, 5000);
  app.dataset.timer = timer; // cleared by the router on navigation
}
