import { escapeHtml } from "./app.js";

export function renderSignIn(app, submit, notice) {
  app.innerHTML = `
    <section class="section auth-card">
      <h1>Sign in</h1>
      <p role="status">${escapeHtml(notice)}</p>
      <form method="post">
        <div>
          <label for="sign-in-email">Email</label>
          <input id="sign-in-email" inputmode="email" autocomplete="username" required>
        </div>
        <div>
          <label for="sign-in-password">Password</label>
          <input id="sign-in-password" type="password" autocomplete="current-password" required>
        </div>
        <button class="btn btn-primary" type="submit">Sign in</button>
      </form>
      <p class="auth-status" role="status"></p>
      <p class="auth-error" role="alert"></p>
      <a href="#accept-invitation">Accept an invitation</a>
    </section>`;
  const email = app.querySelector("#sign-in-email");
  const password = app.querySelector("#sign-in-password");
  bindForm(app, {
    pending: "Signing in…",
    run: () => {
      const body = { email: email.value.trim(), password: password.value };
      password.value = "";
      return submit("/auth/login", body);
    },
    error: (status) => {
      if ([400, 401, 422].includes(status)) return "Email or password is incorrect.";
      if (status === 403) return "Sign-in is not available for this account.";
      if (status === 429) return "Too many attempts. Wait a moment and try again.";
      return "Could not sign in. Try again.";
    },
    retryFocus: password,
  });
}

export function renderInviteAcceptance(app, submit, notice) {
  app.innerHTML = `
    <section class="section auth-card">
      <h1>Accept an invitation</h1>
      <p>Enter the invitation token you received from an administrator.</p>
      <p role="status">${escapeHtml(notice)}</p>
      <form method="post">
        <div>
          <label for="invite-token">Invitation token</label>
          <input id="invite-token" type="password" autocomplete="off" required>
        </div>
        <div>
          <label for="invite-password">New password</label>
          <input id="invite-password" type="password" autocomplete="new-password"
                 aria-describedby="invite-password-help" required>
          <small id="invite-password-help">Use 12 to 256 characters.</small>
        </div>
        <button class="btn btn-primary" type="submit">Accept invitation</button>
      </form>
      <p class="auth-status" role="status"></p>
      <p class="auth-error" role="alert"></p>
      <a href="#signin">Back to sign in</a>
    </section>`;
  const token = app.querySelector("#invite-token");
  const password = app.querySelector("#invite-password");
  bindForm(app, {
    pending: "Accepting invitation…",
    run: async () => {
      const length = [...password.value].length;
      if (length < 12 || length > 256 || new TextEncoder().encode(password.value).length > 1024) {
        throw new Error("invalid-password");
      }
      const body = { token: token.value.trim(), password: password.value };
      if (!body.token) throw new Error("missing-token");
      token.value = "";
      password.value = "";
      await submit("/auth/accept-invitation", body);
    },
    error: (status, message) => {
      if (message === "invalid-password") return "Use a password with 12 to 256 characters.";
      if (message === "missing-token") return "Enter your invitation token.";
      if (status === 400) return "This invitation is invalid, expired, or already used.";
      if (status === 409) return "This invitation conflicts with an existing account. Contact an administrator.";
      if (status === 403) return "Invitation acceptance was not permitted.";
      if (status === 422) return "Check the invitation token and password and try again.";
      return "Could not accept the invitation. Try again.";
    },
    retryFocus: (err) => err.message === "invalid-password" ? password : token,
  });
}

function bindForm(app, { pending, run, error, retryFocus }) {
  const form = app.querySelector("form");
  const button = app.querySelector("button");
  const status = app.querySelector(".auth-status");
  const alert = app.querySelector(".auth-error");
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (button.disabled) return;
    button.disabled = true;
    form.setAttribute("aria-busy", "true");
    alert.textContent = "";
    status.textContent = pending;
    try {
      await run();
    } catch (err) {
      if (!app.isConnected) return;
      alert.textContent = error(err.status, err.message);
      (typeof retryFocus === "function" ? retryFocus(err) : retryFocus).focus();
    } finally {
      status.textContent = "";
      form.removeAttribute("aria-busy");
      button.disabled = false;
    }
  });
}
