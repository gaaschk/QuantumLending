# Browser sign-in and user management

Open the application at the configured same origin. Sign in with your email and
password. The browser uses the HttpOnly session cookie; refreshing the page
restores the session with `/api/v1/auth/me`. Sign out from the header. If the
server does not confirm sign-out, the UI hides the private screens and offers a
retry.

- Only administrators see the lending screens and demo clock.
- Users with `read_users` see User management. Invitations require both
  `write_users` and `assign_roles`; changing a role requires `assign_roles`,
  and deactivating or reactivating an account requires `delete_users`.
- To invite someone, enter their email and username and choose `viewer`,
  `editor`, or `admin`. Copy the one-time token from the confirmation, share it
  privately, then dismiss it. The token expires after 24 hours.
- The recipient opens **Accept an invitation** from the sign-in screen and
  enters the token and a new password (12–256 characters). They then sign in
  with the invited email. The token is not part of any URL.

The browser does not persist passwords, the invitation token, or the CSRF token
in `localStorage` or `sessionStorage`. The CSRF token in the session response is
kept in memory and sent on authenticated writes. Backend authorization remains
mandatory, including checks for self-edits, last-administrator changes, and
account state.

## Browser smoke test

Run from the repository root with Node.js 22+ and Chrome or Chromium:

```sh
CHROME_BIN=/path/to/chrome node tests/browser_auth.mjs
```

The test serves the actual static files with a local API contract fixture. It
uses a disposable browser profile, tests success and failure paths, and prints
no account fields or tokens.

To use the same browser checks against the real application, run an integrated
build with a **fresh, disposable** PostgreSQL database. Migrate it, seed the
RBAC catalog and a synthetic admin, and configure `LOS_AUTH_INSECURE_LOCAL=1`
and `LOS_AUTH_ORIGIN` for the exact loopback origin. Then run:

```sh
QL_UI_TEST_URL=http://127.0.0.1:8000 \
QL_UI_ADMIN_EMAIL='your-synthetic-admin-email' \
QL_UI_ADMIN_PASSWORD='your-synthetic-admin-password' \
CHROME_BIN=/path/to/chrome node tests/browser_auth.mjs
```

Substitute the placeholders with synthetic values (or use the fixture admin
defaults). This mode creates and updates a fixed synthetic account, so use a
fresh database for each run. Do not use it against a database with real data.
In production, use HTTPS and do not enable insecure local mode.

### Invitation email settings

The server operator enables storage and chooses permitted SMTP destinations once:
set `LOS_INVITE_SETTINGS_KEY` to a dedicated Fernet key, and set
`LOS_INVITE_SMTP_ALLOWED_RELAYS` to a comma-separated list of exact
`hostname:port` pairs for trusted implicit-TLS mail relays (typically port 465).
Keep the key outside the database and back it up securely; after changing the
key, re-enter the relay password. Do not list internal services or generic
ports. The existing public HTTPS `LOS_AUTH_ORIGIN` is used in the email.

In **User management → Invitation email settings**, admins choose an approved
relay and save its username, sender address, and password. The app encrypts the
password in PostgreSQL and never sends it back to the browser. Use printable ASCII
for the relay username and password. Changes take effect without an app restart
and do not send email. Without usable saved settings, the email option is disabled
and the API rejects email delivery requests. Manual invitation tokens still work.

Select **Send invitation by email** when creating an invitation. The email
contains a one-time token as text, not in the link. If the relay's acceptance
cannot be confirmed, the same token is shown for private manual delivery.

The **Invitations** list in User Management shows earlier invites without exposing
their tokens. **Resend email** works for pending or expired invitations. It
sends to the original address with the original role, invalidates the earlier
token, and gives the new token 24 hours. If the mail server does not confirm
acceptance, the UI shows the new token for private manual sharing. Accepted
or revoked invitations cannot be resent.
