// LOS Demo UI — top-level router & shared helpers.
// Vanilla ES modules; no build step. Hash routing keeps every screen deep-linkable.

import { renderDashboard } from "./dashboard.js";
import { renderApplications, handleApplicationForm } from "./applications.js";
import { renderLoansList } from "./loans.js";
import { renderLoanDetail } from "./loan.js";
import { renderAudit } from "./audit.js";

export const API_BASE = "/api/v1";

export class ApiError extends Error {
  constructor(status, detail) {
    super(detail || `Request failed with status ${status}`);
    this.status = status;
  }
}

// fetch wrapper: JSON in, JSON out, throws ApiError on non-2xx
export async function api(path, { method = "GET", body } = {}) {
  const res = await fetch(`${API_BASE}${path}`, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      detail = data.detail || detail;
    } catch {
      /* keep default detail */
    }
    throw new ApiError(res.status, detail);
  }
  const text = await res.text();
  return text ? JSON.parse(text) : null;
}

// --- formatting helpers --------------------------------------------------

export function money(value) {
  const num = Number.parseFloat(String(value ?? "0"));
  if (!Number.isFinite(num)) return "—";
  return num.toLocaleString("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: 2,
  });
}

export function fmtDate(value) {
  if (!value) return "—";
  const d = new Date(`${value}T00:00:00`);
  if (Number.isNaN(d.getTime())) return String(value);
  return d.toISOString().slice(0, 10);
}

export function badge(text) {
  const cls = String(text || "").toLowerCase().replace(/[^a-z0-9]/g, "");
  return `<span class="badge ${cls}">${escapeHtml(text)}</span>`;
}

export function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

export function toast(message, isError = false) {
  const el = document.createElement("div");
  el.className = `toast${isError ? " error" : ""}`;
  el.textContent = message;
  document.body.appendChild(el);
  setTimeout(() => el.remove(), 3200);
}

export function el(html) {
  const tpl = document.createElement("template");
  tpl.innerHTML = html.trim();
  return tpl.content.firstElementChild;
}

// --- router ---------------------------------------------------------------

async function route() {
  const app = document.getElementById("app");
  // Clear any poll timer a previous screen scheduled.
  if (app.dataset.timer) {
    clearInterval(Number(app.dataset.timer));
    delete app.dataset.timer;
  }
  const hash = window.location.hash || "#dashboard";
  const [path, param] = hash.slice(1).split("/");
  setActiveNav(path);
  try {
    switch (path) {
      case "applications":
        await renderApplications(app);
        handleApplicationForm();
        break;
      case "loans":
        await renderLoansList(app);
        break;
      case "loan":
        await renderLoanDetail(app, decodeURIComponent(param));
        break;
      case "audit":
        await renderAudit(app);
        break;
      case "dashboard":
      default:
        await renderDashboard(app);
        break;
    }
  } catch (err) {
    app.innerHTML = `<div class="section"><h2>Something went wrong</h2><p class="muted">${escapeHtml(err.message)}</p></div>`;
  }
}

function setActiveNav(path) {
  document.querySelectorAll(".main-nav a").forEach((a) => {
    a.classList.toggle("active", a.dataset.route === path);
  });
}

window.addEventListener("hashchange", route);

// --- header clock -----------------------------------------------------------

async function refreshClock() {
  try {
    const data = await api("/clock");
    document.getElementById("clock-today").textContent = data.today;
  } catch (err) {
    document.getElementById("clock-today").textContent = "—";
  }
}

function bindClockControls() {
  document.querySelectorAll("[data-days]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const days = Number.parseInt(btn.dataset.days, 10);
      try {
        const data = await api("/clock/advance", {
          method: "POST",
          body: { days },
        });
        document.getElementById("clock-today").textContent = data.today;
        await route(); // re-render current screen with new "today"
      } catch (err) {
        toast(err.message, true);
      }
    });
  });
}

// --- boot ------------------------------------------------------------------

refreshClock();
bindClockControls();
route();
