// Audit log: filterable table of every recorded state change.

import { api, escapeHtml, fmtDate } from "./app.js";

export async function renderAudit(app) {
  app.innerHTML = `
    <h1>Audit log</h1>
    <p class="muted small">Every state change recorded by the in-memory audit log (newest first).</p>

    <div class="section">
      <div class="filter-bar">
        <div class="filter-group">
          <label for="audit-q">Search</label>
          <input id="audit-q" type="search" placeholder="action, actor, subject…">
        </div>
        <div class="filter-group">
          <label for="audit-actor">Actor</label>
          <select id="audit-actor"><option value="">All actors</option></select>
        </div>
        <div class="form-actions" style="margin:0">
          <button id="audit-refresh" class="btn">Refresh</button>
        </div>
      </div>
    </div>

    <div class="section">
      <div class="table-wrap"><table id="tbl-audit"></table></div>
    </div>
  `;

  const qEl = document.getElementById("audit-q");
  const actorEl = document.getElementById("audit-actor");

  const refresh = async () => {
    const entries = await api("/audit");
    const actors = [...new Set(entries.map((e) => e.actor))].sort();
    actorEl.innerHTML = `<option value="">All actors</option>${actors
      .map((a) => `<option>${escapeHtml(a)}</option>`)
      .join("")}`;
    const q = qEl.value.toLowerCase();
    const actor = actorEl.value;

    const filtered = [...entries]
      .reverse()
      .filter((e) => {
        if (actor && e.actor !== actor) return false;
        if (!q) return true;
        return `${e.ts} ${e.actor} ${e.action} ${e.subject_type} ${e.subject_id} ${JSON.stringify(e.detail || {})}`
          .toLowerCase()
          .includes(q);
      })
      .slice(0, 100);

    const tbl = document.getElementById("tbl-audit");
    tbl.innerHTML = filtered.length
      ? `<thead><tr><th>Date</th><th>Actor</th><th>Action</th><th>Subject</th><th>Detail</th></tr></thead>
         <tbody>${filtered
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
      : '<tbody><tr><td class="empty">No matching entries</td></tr></tbody>';
  };

  qEl.addEventListener("input", refresh);
  actorEl.addEventListener("change", refresh);
  document.getElementById("audit-refresh").addEventListener("click", refresh);

  await refresh();
  const timer = setInterval(refresh, 10000);
  app.dataset.timer = timer;
}
