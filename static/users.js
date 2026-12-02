import { escapeHtml } from "./app.js";

const ROLES = ["admin", "editor", "viewer"];
const roleOptions = (selected) => ROLES.map((role) =>
  `<option${role === selected ? " selected" : ""}>${role}</option>`).join("");

export async function renderUsers(app, api, identity) {
  const has = (permission) => identity.permissions.includes(permission);
  app.innerHTML = `
    <h1>User management</h1>
    ${identity.roles.includes("admin") ? smtpSection() : ""}
    ${has("write_users") && has("assign_roles") ? inviteSection() : ""}
    <section class="section">
      <h2>Users</h2>
      <p id="users-status" role="status">Loading users…</p>
      <p id="users-error" class="auth-error" role="alert"></p>
      <button class="btn" id="retry-users" type="button" hidden>Retry loading users</button>
      <div class="table-wrap" id="users-list"></div>
    </section>`;

  const list = app.querySelector("#users-list");
  const status = app.querySelector("#users-status");
  const error = app.querySelector("#users-error");
  const retry = app.querySelector("#retry-users");
  const invite = app.querySelector("#invite-user");
  if (invite) bindInvite(app, api);
  const smtp = app.querySelector("#invitation-smtp");
  if (smtp) bindSMTP(smtp, api, (enabled) => setInviteEmailEnabled(app, enabled));
  const load = async () => {
    retry.hidden = true;
    error.textContent = "";
    status.textContent = "Loading users…";
    try {
      const { users } = await api("/admin/users");
      if (invite) invite.hidden = false;
      if (!users.length) {
        status.textContent = "No users found.";
        return;
      }
      status.textContent = "";
      list.innerHTML = `<table aria-label="Users"><thead><tr>
        <th scope="col">Username</th><th scope="col">Email</th><th scope="col">Roles</th>
        <th scope="col">Status</th><th scope="col">Actions</th>
        </tr></thead><tbody></tbody></table>`;
      const tbody = list.querySelector("tbody");
      for (const user of users) {
        const row = document.createElement("tr");
        tbody.append(row);
        bindUserRow(row, user, identity, has, api, status, error);
      }
    } catch {
      if (!app.isConnected) return;
      status.textContent = "";
      error.textContent = "Could not load users.";
      retry.hidden = false;
    }
  };
  retry.addEventListener("click", load);
  await load();
}

function smtpSection() {
  return `
    <details class="section" id="invitation-smtp">
      <summary>Invitation email settings</summary>
      <p role="status"></p>
      <form method="post" autocomplete="off" hidden>
        <div class="form-grid">
          <label>SMTP relay <select name="relay" required></select></label>
          <label>SMTP username <input name="username" maxlength="254" required></label>
          <label>Sender email <input name="sender" type="email" maxlength="254" required></label>
          <label>SMTP password <input name="password" type="password" maxlength="1024" autocomplete="new-password"></label>
        </div>
        <p>Leave the password blank to keep it for the same relay and username. Saving does not send email.</p>
        <button class="btn btn-primary" type="submit">Save email settings</button>
      </form>
    </details>`;
}

function bindSMTP(section, api, setEmailEnabled) {
  const form = section.querySelector("form");
  const status = section.querySelector("[role=status]");
  const submit = form.querySelector("button");
  const inputs = form.elements;
  const show = (data) => {
    inputs.relay.replaceChildren(...data.allowed_relays.map((relay) => new Option(relay, relay)));
    const savedRelay = `${data.host}:${data.port}`;
    if (data.allowed_relays.includes(savedRelay)) inputs.relay.value = savedRelay;
    inputs.username.value = data.username;
    inputs.sender.value = data.sender;
    inputs.password.value = "";
    inputs.password.required = !data.has_password;
    form.hidden = !data.editable;
    setEmailEnabled(data.email_enabled === true);
  };
  const load = async () => {
    status.textContent = "Loading email settings…";
    try {
      const data = await api("/admin/invitation-smtp");
      show(data);
      status.textContent = data.editable ? "" : "Ask the server operator to enable credential storage and approve an SMTP relay.";
    } catch {
      setEmailEnabled(false);
      status.textContent = "Could not load email settings. Reload this page to retry.";
    }
  };
  void load();
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (submit.disabled) return;
    const [host, port] = inputs.relay.value.split(":");
    const body = { host, port: Number(port), username: inputs.username.value, sender: inputs.sender.value };
    if (inputs.password.value) body.password = inputs.password.value;
    submit.disabled = true;
    try {
      show(await api("/admin/invitation-smtp", { method: "PUT", body }));
      status.textContent = "Email settings saved.";
    } catch (err) {
      status.textContent = err.status === 422
        ? "Check the relay and sender. Use printable ASCII credentials and enter the password when changing the relay or username."
        : "Could not save email settings.";
    } finally {
      submit.disabled = false;
    }
  });
}

function inviteSection() {
  return `
    <section class="section" id="invite-user" hidden>
      <h2>Invite a user</h2>
      <form id="invite-form" method="post">
        <div class="form-grid">
          <div><label for="user-email">Email</label>
            <input id="user-email" inputmode="email" autocomplete="off" required></div>
          <div><label for="user-name">Username</label>
            <input id="user-name" autocomplete="off" required></div>
          <div><label for="user-role">Role</label>
            <select id="user-role">${roleOptions("viewer")}</select></div>
        </div>
        <label><input id="send-invite-email" type="checkbox" disabled
          aria-describedby="invite-email-help"> Send invitation by email</label>
        <p id="invite-email-help">Save usable SMTP settings to enable email. You can still share an invitation token manually.</p>
        <div class="form-actions"><button class="btn btn-primary" type="submit">Create invitation</button></div>
      </form>
      <p id="create-invite-status" role="status"></p>
      <p id="create-invite-error" role="alert" class="auth-error"></p>
      <div class="invite-result" hidden>
        <p>Share this token privately. It is shown once and expires in 24 hours.
          The recipient can enter it on the Accept an invitation screen.</p>
        <label for="created-token">One-time invitation token</label>
        <input id="created-token" readonly autocomplete="off" spellcheck="false">
        <div class="form-actions"><button class="btn" type="button">Dismiss token</button></div>
      </div>
    </section>`;
}

function setInviteEmailEnabled(app, enabled) {
  const checkbox = app.querySelector("#send-invite-email");
  if (!checkbox) return;
  if (!enabled) checkbox.checked = false;
  checkbox.disabled = !enabled;
  app.querySelector("#invite-email-help").hidden = enabled;
}

function bindInvite(app, api) {
  const form = app.querySelector("#invite-form");
  const button = form.querySelector("button");
  const email = app.querySelector("#user-email");
  const username = app.querySelector("#user-name");
  const role = app.querySelector("#user-role");
  const sendEmail = app.querySelector("#send-invite-email");
  const result = app.querySelector(".invite-result");
  const token = app.querySelector("#created-token");
  const status = app.querySelector("#create-invite-status");
  const error = app.querySelector("#create-invite-error");
  const clearToken = () => {
    token.value = "";
    result.hidden = true;
  };
  result.querySelector("button").addEventListener("click", () => {
    clearToken();
    status.textContent = "Invitation token dismissed.";
    button.focus();
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (button.disabled) return;
    error.textContent = "";
    const body = { email: email.value.trim(), username: username.value.trim(), role: role.value };
    if (!/^[^\s@]+@[^\s@]+$/.test(body.email) || [...body.email].length > 255) {
      error.textContent = "Enter a valid email address (up to 255 characters).";
      email.focus();
      return;
    }
    if (!body.username || [...body.username].length > 150) {
      error.textContent = "Enter a username with up to 150 characters.";
      username.focus();
      return;
    }
    if (!sendEmail.disabled && sendEmail.checked) body.send_email = true;
    clearToken();
    button.disabled = true;
    status.textContent = "Creating invitation…";
    try {
      const data = await api("/admin/invitations", { method: "POST", body });
      if (data?.email_status === "accepted") {
        form.reset();
        status.textContent = "Invitation accepted by the mail server.";
        return;
      }
      if (typeof data?.token !== "string" || !data.token) throw new Error("Invalid invitation response");
      form.reset();
      token.value = data.token;
      result.hidden = false;
      status.textContent = data.email_status === "unconfirmed"
        ? "Email delivery could not be confirmed. You can share this same token privately."
        : "Invitation created.";
      token.focus();
      token.select();
    } catch (err) {
      if (!app.isConnected) return;
      status.textContent = "";
      if (body.send_email && err.status === 503) {
        setInviteEmailEnabled(app, false);
        error.textContent = "Invitation email is unavailable. Submit again to create a token for manual sharing.";
      } else {
        error.textContent = mutationError(err.status, "create the invitation");
      }
    } finally {
      button.disabled = false;
    }
  });
}

function bindUserRow(row, user, identity, has, api, status, error) {
  const self = String(user.id) === String(identity.id);
  const canAssign = has("assign_roles") && !self;
  const canSetActive = has("delete_users") && (!self || !user.is_active);
  const selected = user.roles.length === 1 && ROLES.includes(user.roles[0]) ? user.roles[0] : "";
  const name = escapeHtml(user.username);
  row.innerHTML = `<th scope="row">${name}${self ? " (you)" : ""}</th>
    <td>${escapeHtml(user.email)}</td>
    <td>${escapeHtml(user.roles.join(", ") || "No role")}</td>
    <td>${user.is_active ? "Active" : "Inactive"}</td>
    <td><div class="user-controls">
      ${canAssign ? `<select aria-label="Role for ${name}" data-role>
        <option value="" ${selected ? "" : "selected"} disabled>Choose role</option>
        ${roleOptions(selected)}</select>
        <button class="btn btn-sm" type="button" data-save aria-label="Save role for ${name}">Save role</button>` : ""}
      ${canSetActive ? `<button class="btn btn-sm${user.is_active ? " btn-danger" : ""}"
        type="button" data-active aria-label="${user.is_active ? "Deactivate" : "Reactivate"} ${name}">${user.is_active ? "Deactivate" : "Reactivate"}</button>` : ""}
      ${canAssign || canSetActive ? "" : '<span class="muted">No available actions</span>'}
    </div></td>`;
  const role = row.querySelector("[data-role]");
  const save = row.querySelector("[data-save]");
  const active = row.querySelector("[data-active]");
  const controls = [role, save, active].filter(Boolean);
  const update = async (body, focusSelector) => {
    if (row.getAttribute("aria-busy") === "true") return;
    row.setAttribute("aria-busy", "true");
    controls.forEach((control) => { control.disabled = true; });
    error.textContent = "";
    status.textContent = "Updating user…";
    try {
      const updated = await api(`/admin/users/${encodeURIComponent(user.id)}`, { method: "PATCH", body });
      bindUserRow(row, updated, identity, has, api, status, error);
      status.textContent = "User updated.";
    } catch (err) {
      if (!row.isConnected) return;
      status.textContent = "";
      error.textContent = mutationError(err.status, "update the user");
    } finally {
      row.removeAttribute("aria-busy");
      controls.forEach((control) => { control.disabled = false; });
      if (row.isConnected && document.activeElement === document.body) {
        row.querySelector(focusSelector)?.focus();
      }
    }
  };
  save?.addEventListener("click", () => {
    if (role.value && role.value !== selected) update({ role: role.value }, "[data-save]");
  });
  active?.addEventListener("click", () => update({ is_active: !user.is_active }, "[data-active]"));
}

function mutationError(status, action) {
  if (status === 403) return `You are not permitted to ${action}.`;
  if (status === 409) return `Could not ${action} because it conflicts with an existing account or protected change.`;
  if (status === 404) return "This user was not found. Reload the page to refresh the list.";
  if (status === 422 || status === 400) return `Could not ${action}. Check the supplied values.`;
  return `Could not ${action}. Try again.`;
}
