// Audit log: filterable table of every recorded state change.

import { escapeHtml, fmtDate, money, pollScreen, toast } from "./app.js";

const amountFields = new Set(["amount", "principal", "interest", "balance", "payment", "expected", "fees"]);
const detailLabels = {
  rate_percent: "Interest rate",
  payment: "Monthly payment",
  expected: "Expected payment",
  term_months: "Term",
  band: "Risk band",
  bucket: "Delinquency",
  until: "Forbearance until",
};

function detailLabel(key) {
  const words = key.replaceAll("_", " ").replace(/\bid\b/g, "ID");
  return Object.hasOwn(detailLabels, key) ? detailLabels[key] : words.charAt(0).toUpperCase() + words.slice(1);
}

function detailValue(key, value) {
  if (value == null) return "Not set";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (Array.isArray(value)) return value.map((item) => detailValue(key, item)).join(", ") || "None";
  if (typeof value === "object") return formatAuditDetail(value);
  const text = String(value);
  if (amountFields.has(key) && /^-?\d+(\.\d+)?$/.test(text)) return money(text);
  if (key === "rate_percent" && /^\d+(\.\d+)?$/.test(text)) return `${text}%`;
  if (key === "term_months") return `${text} months`;
  if (key === "bucket" && /^d\d+$/.test(text)) return `${text.slice(1)}+ days past due`;
  if (key === "kind") return detailLabel(text);
  return text;
}

function formatAuditDetail(detail) {
  if (detail == null || detail === "") return "No additional details";
  if (typeof detail !== "object" || Array.isArray(detail)) return detailValue("", detail);
  return Object.entries(detail)
    .map(([key, value]) => `${detailLabel(key)}: ${detailValue(key, value)}`)
    .join("; ") || "No additional details";
}

export function formatAuditEntryDetail({ action, detail, context }) {
  if (action === "notification.sent" || action === "document.generated") {
    if (context?.title || context?.text) {
      const prefix = action === "notification.sent" ? "Simulated notification" : "Generated document";
      const content = [context.title, context.text].filter(Boolean).join(": ").replace(/\s+/g, " ").trim();
      return `${prefix}: ${content}`;
    }
    const missing = action === "notification.sent" ? "Original message unavailable" : "Original document unavailable";
    return detail && Object.keys(detail).length ? `${missing}. ${formatAuditDetail(detail)}` : missing;
  }
  if (action === "application.approved" || action === "application.declined") {
    const outcome = action.endsWith(".approved") ? "Application approved" : "Application declined";
    return detail && Object.keys(detail).length ? `${outcome}. ${formatAuditDetail(detail)}` : outcome;
  }
  if (action === "application.underwriting" && (!detail || !Object.keys(detail).length)) {
    return "Underwriting review started";
  }
  if (action === "payment.posted" && detail && typeof detail === "object" && !Array.isArray(detail)) {
    return formatAuditDetail({ ...detail, fees: detail.fees ?? "Not tracked" });
  }
  return formatAuditDetail(detail);
}

export async function renderAudit(app, api) {
  app.innerHTML = `
    <h1>Audit log</h1>
    <p class="muted small">Recorded lending activity (newest first).</p>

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
        return `${e.ts} ${e.actor} ${e.action} ${e.subject_type} ${e.subject_id} ${formatAuditEntryDetail(e)} ${JSON.stringify(e.detail || {})}`
          .toLowerCase()
          .includes(q);
      })
      .slice(0, 100);

    const tbl = app.querySelector("#tbl-audit");
    tbl.innerHTML = filtered.length
      ? `<thead><tr><th>Date</th><th>Actor</th><th>Action</th><th>Subject</th><th>Detail</th></tr></thead>
         <tbody>${filtered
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
      : '<tbody><tr><td class="empty">No matching entries</td></tr></tbody>';
  };

  const refreshOnInput = () => refresh().catch((err) => {
    if (app.isConnected) toast(err.message, true);
  });
  qEl.addEventListener("input", refreshOnInput);
  actorEl.addEventListener("change", refreshOnInput);
  app.querySelector("#audit-refresh").addEventListener("click", refreshOnInput);

  await refresh();
  pollScreen(app, refresh, 10000);
}
