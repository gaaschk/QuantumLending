// LOS Demo UI — top-level router & shared helpers.
// Vanilla ES modules; no build step. Hash routing keeps every screen deep-linkable.

import { renderDashboard } from "./dashboard.js";
import { renderApplications } from "./applications.js";
import { renderLoansList } from "./loans.js";
import { renderLoanDetail } from "./loan.js";
import { renderAudit } from "./audit.js";
import { renderSignIn, renderInviteAcceptance } from "./auth-ui.js";
import { renderUsers } from "./users.js";

export const API_BASE = "/api/v1";

export class ApiError extends Error {
  constructor(status, detail) {
    super(detail || `Request failed with status ${status}`);
    this.status = status;
  }
}

// Use only same-origin paths. Auth cookies are managed by the browser.
async function request(path, { method = "GET", body, signal, csrf, safeErrors = false } = {}) {
  const headers = {};
  if (body) headers["Content-Type"] = "application/json";
  if (csrf && !["GET", "HEAD", "OPTIONS"].includes(method)) headers["X-CSRF-Token"] = csrf;
  const res = await fetch(`${API_BASE}${path}`, {
    method,
    headers,
    body: body ? JSON.stringify(body) : undefined,
    credentials: "same-origin",
    cache: "no-store",
    redirect: "error",
    signal,
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    if (!safeErrors && ![401, 403].includes(res.status)) {
      try {
        const data = await res.json();
        if (typeof data.detail === "string") detail = data.detail;
      } catch {
        /* keep default detail */
      }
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
  el.setAttribute("role", isError ? "alert" : "status");
  el.textContent = message;
  document.body.appendChild(el);
  setTimeout(() => el.remove(), 3200);
}

export function el(html) {
  const tpl = document.createElement("template");
  tpl.innerHTML = html.trim();
  return tpl.content.firstElementChild;
}

// --- session and router ---------------------------------------------------

const main = document.getElementById("app");
const nav = document.querySelector(".main-nav");
const clock = document.getElementById("lending-clock");
const clockToday = document.getElementById("clock-today");
const account = document.getElementById("account");
let identity = null;
let state = "checking";
let notice = "";
let lendingDenied = false;
let usersDenied = false;
let screenController;
let restoreController;
let publicMutationPending = false;

const canLend = () => identity?.roles.includes("admin") && !lendingDenied;
const canReadUsers = () => identity?.permissions.includes("read_users") && !usersDenied;

function updateHeader(path, ready) {
  account.hidden = !ready;
  clock.hidden = !ready || path === "users" || !canLend();
  if (clock.hidden) clockToday.textContent = "—";
  let visibleLinks = 0;
  nav.querySelectorAll("a").forEach((link) => {
    const routeName = link.dataset.route;
    link.hidden = !ready || !(routeName === "users" ? canReadUsers() : canLend());
    if (!link.hidden) visibleLinks++;
    const active = !link.hidden && (routeName === path || (path === "loan" && routeName === "loans"));
    link.classList.toggle("active", active);
    if (active) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
  nav.hidden = !visibleLinks;
}

function setSession(next, message = "") {
  identity = next;
  state = next ? "ready" : "signed-out";
  notice = message;
  lendingDenied = false;
  usersDenied = false;
  document.querySelectorAll(".toast").forEach((item) => item.remove());
  route();
}

function checkedIdentity(data) {
  if (!data?.id || !data.csrf_token || !Array.isArray(data.roles) || !Array.isArray(data.permissions)) {
    throw new Error("Invalid session response");
  }
  return data;
}

async function restoreSession() {
  restoreController?.abort();
  const controller = new AbortController();
  restoreController = controller;
  state = "checking";
  identity = null;
  route();
  try {
    const data = await request("/auth/me", { signal: controller.signal, safeErrors: true });
    if (!controller.signal.aborted) setSession(checkedIdentity(data));
  } catch (err) {
    if (controller.signal.aborted) return;
    if (err.status === 401 || err.status === 403) {
      setSession(null, err.status === 403 ? "This account cannot access the application." : "");
    } else {
      state = "restore-error";
      route();
    }
  }
}

async function publicMutation(path, body) {
  if (publicMutationPending) throw new Error("A request is already pending");
  publicMutationPending = true;
  try {
    const data = await request(path, { method: "POST", body, safeErrors: true });
    if (path === "/auth/login") {
      setSession(checkedIdentity(data));
    } else {
      history.replaceState(null, "", "#signin");
      setSession(null, "Invitation accepted. Sign in with your invited email and new password.");
    }
  } finally {
    publicMutationPending = false;
  }
}

async function signOut() {
  if (!identity || state === "signing-out") return;
  const retry = state === "logout-error";
  state = "signing-out";
  document.querySelectorAll(".toast").forEach((item) => item.remove());
  route();
  try {
    // Re-read /me only on retry: the first request may have succeeded, or the
    // cookie may have changed in another tab.
    if (retry) {
      identity = checkedIdentity(await request("/auth/me", { safeErrors: true }));
    }
    await request("/auth/logout", { method: "POST", csrf: identity.csrf_token, safeErrors: true });
  } catch (err) {
    if (err.status !== 401) {
      state = "logout-error";
      route();
      return;
    }
  }
  history.replaceState(null, "", "#signin");
  setSession(null, "You signed out.");
}

function messageScreen(app, heading, message, { error = false, button, retry } = {}) {
  app.innerHTML = `<section class="section auth-card"><h1>${heading}</h1>
    <p role="${error ? "alert" : "status"}">${message}</p>
    ${button ? `<button class="btn" type="button">${button}</button>` : ""}</section>`;
  if (button) app.querySelector("button").addEventListener("click", retry);
}

function authenticatedApi(controller, area) {
  return async (path, options = {}) => {
    const { signal } = controller;
    signal.throwIfAborted();
    const csrf = identity.csrf_token;
    try {
      const data = await request(path, { ...options, signal, csrf, safeErrors: area === "users" });
      signal.throwIfAborted();
      return data;
    } catch (err) {
      if (!signal.aborted) {
        if (err.status === 401) {
          setSession(null, "Your session ended. Sign in again.");
        } else if (err.status === 403) {
          await handleForbidden(area, path, options.method, signal);
        }
      }
      throw err;
    }
  };
}

async function handleForbidden(area, path, method, signal) {
  try {
    // 403 can also mean that the account was locked or disabled. Do not
    // leave private data on screen after finding out the session is unusable.
    const current = checkedIdentity(await request("/auth/me", { signal, safeErrors: true }));
    if (signal.aborted) return;
    const identityKeys = ["id", "email", "username", "roles", "permissions", "csrf_token"];
    if (identityKeys.some((key) => JSON.stringify(current[key]) !== JSON.stringify(identity[key]))) {
      setSession(current);
      return;
    }
    if (area === "lending") {
      lendingDenied = true;
      route();
    } else if (path === "/admin/users" && !method) {
      usersDenied = true;
      route();
    }
  } catch (err) {
    if (signal.aborted) return;
    if (err.status === 401 || err.status === 403) {
      setSession(null, "Your account no longer has access. Sign in again.");
    } else {
      identity = null;
      state = "restore-error";
      route();
    }
  }
}

export function pollScreen(app, refresh, interval) {
  if (!app.isConnected) return;
  let running = false;
  app.dataset.timer = setInterval(async () => {
    if (running || !app.isConnected) return;
    running = true;
    try {
      await refresh();
    } catch {
      // The API wrapper handles access loss; retry other errors next tick.
    } finally {
      running = false;
    }
  }, interval);
}

async function route({ focus = true } = {}) {
  screenController?.abort();
  const controller = new AbortController();
  screenController = controller;
  const previous = main.firstElementChild;
  if (previous?.dataset.timer) clearInterval(Number(previous.dataset.timer));
  const app = document.createElement("div");
  main.replaceChildren(app);
  if (focus) main.focus();
  let hash = window.location.hash;
  if (!hash || hash === "#signin" || (hash === "#accept-invitation" && state === "ready")) {
    hash = state === "ready" && !identity.roles.includes("admin") &&
      identity.permissions.includes("read_users") ? "#users" : "#dashboard";
  }
  const [path, param] = hash.slice(1).split("/");
  updateHeader(path, state === "ready");
  if (state === "checking" || state === "signing-out") {
    app.innerHTML = `<p class="loading" role="status">${state === "checking" ? "Checking your session…" : "Signing out…"}</p>`;
    return;
  }
  if (state === "restore-error") {
    messageScreen(app, "Session check failed", "We could not check your session. Try again.",
      { error: true, button: "Retry", retry: restoreSession });
    return;
  }
  if (state === "logout-error") {
    messageScreen(app, "Could not sign out", "The server did not confirm sign-out. Retry before leaving this device.",
      { error: true, button: "Retry sign-out", retry: signOut });
    return;
  }
  if (state !== "ready") {
    if (path === "accept-invitation") renderInviteAcceptance(app, publicMutation, notice);
    else renderSignIn(app, publicMutation, notice);
    return;
  }

  const area = path === "users" ? "users" : "lending";
  const api = authenticatedApi(controller, area);
  if (area === "users" && !canReadUsers()) {
    messageScreen(app, "Access denied", "You do not have permission to view users.", { error: true });
    return;
  }
  if (area === "lending" && !canLend()) {
    messageScreen(app, "Access denied", "You do not have permission to use the lending screens.", { error: true });
    return;
  }

  if (area === "lending") refreshClock(controller, api);
  try {
    switch (path) {
      case "users":
        await renderUsers(app, api, identity);
        break;
      case "applications":
        await renderApplications(app, api);
        break;
      case "loans":
        await renderLoansList(app, api);
        break;
      case "loan":
        await renderLoanDetail(app, api, decodeURIComponent(param || ""));
        break;
      case "audit":
        await renderAudit(app, api);
        break;
      case "dashboard":
      default:
        await renderDashboard(app, api);
        break;
    }
  } catch (err) {
    if (!controller.signal.aborted) {
      messageScreen(app, "Something went wrong", "Could not load this screen.",
        { error: true, button: "Retry", retry: () => route() });
    }
  }
}

window.addEventListener("hashchange", () => route());

// --- header clock -----------------------------------------------------------

async function refreshClock(controller, api) {
  try {
    const data = await api("/clock");
    clockToday.textContent = data.today;
  } catch {
    if (!controller.signal.aborted) clockToday.textContent = "—";
  }
}

function bindClockControls() {
  document.querySelectorAll("[data-days]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const days = Number.parseInt(btn.dataset.days, 10);
      const controller = screenController;
      if (!identity || !canLend() || state !== "ready") return;
      btn.disabled = true;
      try {
        const api = authenticatedApi(controller, "lending");
        await api("/clock/advance", {
          method: "POST",
          body: { days },
        });
        await route({ focus: false }); // re-render current screen with new "today"
      } catch (err) {
        if (!controller.signal.aborted) toast(err.message, true);
      } finally {
        btn.disabled = false;
      }
    });
  });
}

// --- boot ------------------------------------------------------------------

document.getElementById("sign-out").addEventListener("click", signOut);
bindClockControls();
restoreSession();

// Recheck the HttpOnly cookie before a browser history cache can restore UI.
window.addEventListener("pagehide", (event) => {
  if (!event.persisted) return;
  restoreController?.abort();
  identity = null;
  state = "checking";
  document.querySelectorAll(".toast").forEach((item) => item.remove());
  route({ focus: false });
});
window.addEventListener("pageshow", (event) => {
  if (event.persisted) restoreSession();
});
