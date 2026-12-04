// Run with Node 22+: CHROME_BIN=/path/to/chrome node tests/browser_auth.mjs
// Uses a disposable Chrome profile and a loopback HTTP fixture. No npm packages.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as pause } from "node:timers/promises";

const staticRoot = new URL("../static/", import.meta.url);
const external = process.env.QL_UI_TEST_URL;
if (external && !/^http:\/\/(?:127\.0\.0\.1|localhost):\d+$/.test(external)) {
  throw new Error("QL_UI_TEST_URL must point to a disposable loopback app");
}
const password = "synthetic-test-password";
const token = "synthetic-invitation-token";
const correctedToken = "synthetic-corrected-invitation-token";
let currentToken = token;
const csrf = "synthetic-csrf-token";
const admin = { id: "1", username: "synthetic-admin", email: "admin@example.test", roles: ["admin"],
  permissions: ["read_users", "write_users", "assign_roles", "delete_users"] };
const viewer = { id: "2", username: "synthetic-viewer", email: "viewer@example.test", roles: ["viewer"],
  permissions: ["read_users"], is_active: true };
const requests = [];
let loggedIn, issued = false, accepted = false, expired = false, locked = false;
let failRestore = true, failList = true, failLogout = true, denyLending = false, denyList = false;
let releaseList;

const fixture = createServer(async (req, res) => {
  const path = new URL(req.url, "http://localhost").pathname;
  const reply = (status, body) => {
    res.writeHead(status, { "Content-Type": "application/json", "Cache-Control": "no-store" });
    res.end(body === undefined ? "" : JSON.stringify(body));
  };
  if (!path.startsWith("/api/v1/")) {
    try {
      requests.push(`${req.method} ${path}`);
      const file = path === "/" ? "index.html" : path.replace(/^\/assets\/browser-fixture\//, "/").slice(1);
      if (!/^[a-z.-]+$/.test(file)) return reply(404);
      let data = await readFile(new URL(file, staticRoot));
      if (file === "index.html") {
        data = data.toString("utf8").replaceAll("__QL_ASSET_PREFIX__", "/assets/browser-fixture")
          .replace("__QL_RELEASE__", "v9.8.7");
      }
      const contentType = { html: "text/html", js: "text/javascript", css: "text/css" }[file.split(".").at(-1)];
      res.writeHead(200, { "Content-Type": contentType || "application/octet-stream" });
      return res.end(data);
    } catch {
      return reply(404);
    }
  }
  const endpoint = path.slice("/api/v1".length);
  requests.push(`${req.method} ${endpoint}`);
  const session = req.headers.cookie?.includes("fixture_session=present") && !expired && loggedIn;
  if (!["GET", "HEAD"].includes(req.method)) {
    if (req.headers.origin !== `http://${req.headers.host}` || req.url.includes("?")) return reply(400);
    if (!["/auth/login", "/auth/accept-invitation"].includes(endpoint) &&
        req.headers["x-csrf-token"] !== csrf) return reply(403);
  }
  let raw = "";
  for await (const part of req) raw += part;
  const body = raw ? JSON.parse(raw) : {};
  if (endpoint === "/auth/me" && failRestore) {
    failRestore = false;
    return reply(503);
  }
  if (endpoint === "/auth/login") {
    await pause(200);
    const user = body.email === admin.email ? admin : accepted && body.email === viewer.email ? viewer : null;
    if (!user || body.password !== password) return reply(401);
    loggedIn = user;
    expired = false;
    locked = false;
    res.setHeader("Set-Cookie", "fixture_session=present; HttpOnly; Path=/; SameSite=Lax");
    return reply(200, { ...user, csrf_token: csrf });
  }
  if (endpoint === "/auth/accept-invitation") {
    if (!issued || accepted || body.token !== currentToken || body.password !== password) return reply(400);
    accepted = true;
    return reply(204);
  }
  if (!session) return reply(401);
  if (locked) return reply(403);
  if (endpoint === "/auth/me") return reply(200, { ...session, csrf_token: csrf });
  if (endpoint === "/auth/logout") {
    if (failLogout) {
      failLogout = false;
      return reply(503);
    }
    loggedIn = null;
    res.setHeader("Set-Cookie", "fixture_session=; HttpOnly; Path=/; Max-Age=0");
    return reply(204);
  }
  if (endpoint === "/admin/users") {
    if (denyList) return reply(403);
    if (failList) {
      failList = false;
      return reply(503);
    }
    if (req.headers["x-csrf-token"]) return reply(400);
    if (releaseList === null) await new Promise((resolve) => { releaseList = resolve; });
    return reply(200, { users: [{ ...admin, is_active: true }, viewer] });
  }
  if (endpoint === "/admin/invitations") {
    if (session !== admin) return reply(403);
    if (req.method === "GET") return reply(200, { has_more: false, invitations: issued ? [{
      id: "fixture-invitation", email: viewer.email, username: viewer.username, role: "viewer",
      status: accepted ? "accepted" : "pending", created_at: "2026-12-01", expires_at: "2026-12-02",
    }] : [] });
    if (body.email !== viewer.email || body.username !== viewer.username || body.role !== "viewer") return reply(422);
    issued = true;
    return reply(201, { token });
  }
  if (endpoint === "/admin/invitations/fixture-invitation" && req.method === "PATCH") {
    if (session !== admin || accepted) return reply(403);
    if (body.email !== "corrected@example.test") return reply(422);
    currentToken = correctedToken;
    viewer.email = body.email;
    return reply(200, { token: currentToken });
  }
  if (endpoint === "/admin/users/2") {
    if (session !== admin || !["viewer", "editor", undefined].includes(body.role)) return reply(403);
    if (body.role) viewer.roles = [body.role];
    if (typeof body.is_active === "boolean") viewer.is_active = body.is_active;
    return reply(200, viewer);
  }
  if (session !== admin || denyLending) return reply(403);
  if (endpoint === "/clock" || endpoint === "/clock/advance") return reply(200, { today: "2026-01-01" });
  if (endpoint === "/portfolio/summary") return reply(200, { borrowers: 3, applications: 0, loans: 0 });
  if (endpoint === "/servicing/loans") return reply(200, []);
  if (endpoint === "/servicing/loans/loan_1") return reply(200, {
    status: "active", monthly_payment: "1250.50", next_payment_date: "2026-12-30",
    payments: [{ date: "2026-12-02", amount: "1250.50", principal: "1000.00",
      interest: "250.50", status: "posted" }],
  });
  if (endpoint === "/audit") return reply(200, [
    { ts: "2026-12-01", actor: "notifications", action: "notification.sent",
      subject_type: "notification", subject_id: "ntf_demo",
      detail: { kind: "underwriting_decision", channel: "email", borrower_id: "brw_demo" },
      context: { title: "Your loan was approved", text: "Loan loan_1: $20,000 at 5.50% APR." } },
    { ts: "2026-12-01", actor: "documents", action: "document.generated",
      subject_type: "document", subject_id: "doc_demo",
      detail: { kind: "disclosure", loan_id: "loan_1" },
      context: { title: "SYNTHETIC DISCLOSURE (demo)", text: "APR 5.50%, term 60 months." } },
    { ts: "2026-12-01", actor: "documents", action: "document.generated",
      subject_type: "document", subject_id: "doc_missing", detail: { kind: "disclosure" } },
    { ts: "2026-12-01", actor: "underwriting", action: "application.underwriting",
      subject_type: "application", subject_id: "app_1", detail: {} },
    { ts: "2026-12-02", actor: "servicing", action: "payment.posted",
      subject_type: "loan", subject_id: "loan_1",
      detail: { amount: "1250.50", principal: "1000.00", interest: "250.50", note: "<b>demo only</b>" } },
  ]);
  reply(404);
});

const profile = await mkdtemp(join(tmpdir(), "ql-ui-chrome-"));
const chrome = spawn(process.env.CHROME_BIN || (process.platform === "darwin"
  ? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" : "chromium"), [
  "--headless", "--disable-gpu", "--disable-background-networking", "--disable-component-update",
  "--no-first-run", "--no-default-browser-check", "--remote-debugging-port=0", `--user-data-dir=${profile}`,
  "about:blank",
], { stdio: "ignore" });
let browserError;
chrome.on("error", (err) => { browserError = err; });
let socket;
let sequence = 0;
let exceptions = 0;
const pending = new Map();
const waitFor = async (predicate, description) => {
  const until = Date.now() + 6000;
  do {
    if (await predicate()) return;
    await pause(35);
  } while (Date.now() < until);
  throw new Error(`Timed out: ${description}`);
};
const cdp = (method, params) => new Promise((resolve, reject) => {
  const id = ++sequence;
  pending.set(id, { resolve, reject });
  socket.send(JSON.stringify({ id, method, params }));
});
const evaluate = async (expression) => {
  const result = await cdp("Runtime.evaluate", { expression, returnByValue: true });
  if (result.exceptionDetails) throw new Error("Browser expression failed");
  return result.result.value;
};
const visible = (selector) => `!!document.querySelector(${JSON.stringify(selector)})?.getClientRects().length`;
const shown = (selector) => waitFor(() => evaluate(visible(selector)), selector);
const text = (selector, value) => waitFor(() => evaluate(
  `document.querySelector(${JSON.stringify(selector)})?.textContent.includes(${JSON.stringify(value)})`), value);
const fill = (selector, value) => evaluate(
  `document.querySelector(${JSON.stringify(selector)}).value = ${JSON.stringify(value)}; true`);
const click = (selector) => evaluate(`document.querySelector(${JSON.stringify(selector)}).click(); true`);
const hash = (route) => evaluate(`location.hash = ${JSON.stringify(route)}; true`);
const login = async (email, suppliedPassword) => {
  await shown("#sign-in-email");
  await fill("#sign-in-email", email);
  await fill("#sign-in-password", suppliedPassword);
  await click("main button");
};
const noBrowserSecrets = async (invitation = token) => assert.equal(await evaluate(`localStorage.length === 0 &&
  sessionStorage.length === 0 && !document.cookie && !location.search &&
  !location.hash.includes(${JSON.stringify(invitation)})`), true);

try {
  let devPort;
  await waitFor(async () => {
    if (browserError) throw new Error("Chrome could not start; set CHROME_BIN");
    try {
      [devPort] = (await readFile(join(profile, "DevToolsActivePort"), "utf8")).split("\n");
      return !!devPort;
    } catch { return false; }
  }, "Chrome debugging endpoint");
  const tabs = await fetch(`http://127.0.0.1:${devPort}/json/list`).then((res) => res.json());
  socket = new WebSocket(tabs[0].webSocketDebuggerUrl);
  await once(socket, "open");
  socket.addEventListener("message", (event) => {
    const msg = JSON.parse(event.data);
    if (msg.method === "Runtime.exceptionThrown") exceptions++;
    const waiter = pending.get(msg.id);
    if (!waiter) return;
    pending.delete(msg.id);
    if (msg.error) waiter.reject(new Error("Chrome protocol request failed"));
    else waiter.resolve(msg.result);
  });
  if (!external) {
    fixture.listen(0, "127.0.0.1");
    await once(fixture, "listening");
  }
  const origin = external || `http://127.0.0.1:${fixture.address().port}`;
  await cdp("Runtime.enable", {});
  await cdp("Page.navigate", { url: `${origin}/#users` });
  if (!external) {
    await text("h1", "Session check failed");
    await click("main button");
    await login(admin.email, "wrong");
    await text("main [role=alert]", "incorrect");
    assert.equal(await evaluate("document.activeElement.id"), "sign-in-password");
  }
  await login(process.env.QL_UI_ADMIN_EMAIL || admin.email, process.env.QL_UI_ADMIN_PASSWORD || password);
  if (!external) {
    await text(".auth-status", "Signing in");
    assert.equal(await evaluate(visible("#lending-clock")), false);
    await shown("#retry-users");
    await click("#retry-users");
  }
  await shown("#users-list table");
  await shown("#invite-form");
  assert.equal(await evaluate(`[...document.querySelectorAll('#users-list tbody tr')].some((row) =>
    row.querySelector('th').textContent.endsWith('(you)') && !row.querySelector('[data-save], [data-active]'))`), true);
  await fill("#user-email", viewer.email);
  await fill("#user-name", viewer.username);
  await click("#invite-form button");
  await shown("#created-token");
  let inviteToken = await evaluate("document.querySelector('#created-token').value");
  if (!external) assert.equal(inviteToken === token, true);
  await noBrowserSecrets(inviteToken);
  await click(".invite-result button");
  assert.equal(await evaluate("document.querySelector('#created-token').value"), "");
  if (!external) {
    await shown("[data-edit-invite]");
    await click("[data-edit-invite]");
    assert.equal(await evaluate("document.querySelector('#pending-invite-email').value"), "viewer@example.test");
    await fill("#pending-invite-email", "corrected@example.test");
    await click("[data-edit-invite-form] button[type=submit]");
    await text("[data-invite-action-status]", "Email updated");
    await text("[data-invite-rows]", "corrected@example.test");
    await shown("#resent-token");
    inviteToken = await evaluate("document.querySelector('#resent-token').value");
    assert.equal(inviteToken, correctedToken);
    await noBrowserSecrets(inviteToken);
  }
  await hash("dashboard");
  await text("h1", "Dashboard");
  if (!external) {
    await text("#kpi-borrowers", "3");
    await text("#build-version", "v9.8.7");
    await text("#tbl-activity", "Simulated notification: Your loan was approved");
    await text("#tbl-activity", "APR 5.50%, term 60 months");
    assert.equal(requests.includes("GET /app.js"), false);
    const readout = "Amount: $1,250.50; Principal: $1,000.00; Interest: $250.50";
    await text("#tbl-activity tbody tr:first-child td:last-child", readout);
    await text("#tbl-activity tbody tr:first-child td:last-child", "Fees: Not tracked");
    await hash("audit");
    await text("#tbl-audit tbody tr:first-child td:last-child", readout);
    await text("#tbl-audit tbody tr:first-child td:last-child", "Fees: Not tracked");
    await text("#tbl-audit", "Underwriting review started");
    await text("#tbl-audit", "Simulated notification: Your loan was approved");
    await text("#tbl-audit", "APR 5.50%, term 60 months");
    await text("#tbl-audit", "Original document unavailable");
    await text("#tbl-audit tbody tr:first-child td:last-child", "<b>demo only</b>");
    assert.equal(await evaluate("document.querySelector('#tbl-audit tbody td b') === null"), true);
    await fill("#audit-q", "principal: $1,000.00");
    await evaluate("document.querySelector('#audit-q').dispatchEvent(new Event('input'))");
    await waitFor(() => evaluate("document.querySelectorAll('#tbl-audit tbody tr').length === 1"), "formatted audit detail search");
    await hash("loan/loan_1");
    await shown("[data-tab='payments']");
    await click("[data-tab='payments']");
    await text("#loan-tab th:nth-child(3)", "Principal");
    await text("#loan-tab th:nth-child(4)", "Interest");
    await text("#loan-tab th:nth-child(5)", "Fees");
    await text("#loan-tab td:nth-child(3)", "$1,000.00");
    await text("#loan-tab td:nth-child(4)", "$250.50");
    await text("#loan-tab td:nth-child(5)", "Not tracked");
    await click("#clock-forward");
    await waitFor(() => requests.includes("POST /clock/advance"), "clock mutation with CSRF");
  }
  await click("#sign-out");
  if (!external) {
    await text("h1", "Could not sign out");
    assert.equal(await evaluate(visible("#lending-clock")), false);
    await click("main button");
  }
  await text("main [role=status]", "You signed out");
  await click("main a[href='#accept-invitation']");
  await shown("#invite-token");
  if (!external) {
    await fill("#invite-token", "invalid-token");
    await fill("#invite-password", "short");
    await click("main button");
    await text("main [role=alert]", "12 to 256");
    assert.equal(requests.includes("POST /auth/accept-invitation"), false);
    await fill("#invite-password", password);
    await click("main button");
    await text("main [role=alert]", "invalid, expired, or already used");
  }
  await fill("#invite-token", inviteToken);
  await fill("#invite-password", password);
  await click("main button");
  await text("main [role=status]", "Invitation accepted");
  const requestCount = requests.length;
  await login(viewer.email, password);
  await shown("#users-list table");
  assert.equal(await evaluate(`!(${visible("#invite-form")}) && !(${visible("#lending-clock")})
    && !document.querySelector("[data-save]") && !document.querySelector("[data-active]")`), true);
  await hash("loans");
  await text("h1", "Access denied");
  assert.equal(requests.slice(requestCount).some((request) => /clock|servicing|portfolio/.test(request)), false);
  await cdp("Page.reload", {});
  await text("h1", "Access denied");
  await shown("#sign-out");
  if (!external) {
    denyList = true;
    await hash("users");
    await text("main [role=alert]", "permission to view users");
    denyList = false;
  }
  await click("#sign-out");
  await login(process.env.QL_UI_ADMIN_EMAIL || admin.email, process.env.QL_UI_ADMIN_PASSWORD || password);
  await hash("users");
  await shown("#users-list table");
  const row = "#users-list tbody tr:has([aria-label='Role for synthetic-viewer'])";
  await fill(`${row} [data-role]`, "editor");
  await click(`${row} [data-save]`);
  await text(`${row} td:nth-child(3)`, "editor");
  await click(`${row} [data-active]`);
  await text(`${row} td:nth-child(4)`, "Inactive");
  await click(`${row} [data-active]`);
  await text(`${row} td:nth-child(4)`, "Active");
  if (!external) {
    denyLending = true;
    await hash("dashboard");
    await text("main [role=alert]", "permission to use the lending screens");
    assert.equal(await evaluate(visible("#lending-clock")), false);
    await hash("users");
    await shown("#users-list table");
    expired = true;
    await click(`${row} [data-active]`);
    await text("main [role=status]", "Your session ended");
    assert.equal(await evaluate("!document.querySelector('#users-list')"), true);
    await login(admin.email, password);
    await shown("#users-list table");
    locked = true;
    await click(`${row} [data-active]`);
    await text("main [role=status]", "Your account no longer has access");
    assert.equal(await evaluate("!document.querySelector('#users-list')"), true);
    denyLending = false;
    releaseList = null;
    await login(admin.email, password);
    await waitFor(() => typeof releaseList === "function", "pending user list request");
    await text("#users-status", "Loading users");
    await click("#sign-out");
    await text("main [role=status]", "You signed out");
    releaseList();
    assert.equal(await evaluate("!document.querySelector('#users-list')"), true);
  } else {
    await click("#sign-out");
    await text("main [role=status]", "You signed out");
  }
  await noBrowserSecrets();
  assert.equal(exceptions, 0, "unexpected uncaught browser errors");
  console.log(`Browser auth flows passed (${external ? "integrated app" : "contract fixture"}).`);
} finally {
  socket?.close();
  fixture.closeAllConnections();
  fixture.close();
  if (chrome.pid && chrome.exitCode === null) {
    const exited = once(chrome, "exit");
    chrome.kill();
    await exited;
  }
  await rm(profile, { recursive: true, force: true, maxRetries: 3 });
}
