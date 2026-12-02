# Sign-in and sessions

1. Set `DATABASE_URL` to the intended PostgreSQL database and run
   `python -m alembic upgrade head`.
2. [Seed the first administrator](auth-seed-operations.md). Sign in with the
   password used to generate the seed hash, not with the encoded hash itself.
3. Set `LOS_AUTH_ORIGIN` to the exact HTTPS origin the browser uses, including
   any nondefault port. Do not include a path or trailing slash. Leave
   `LOS_AUTH_INSECURE_LOCAL` unset for HTTPS.
4. For HTTP development only, bind the server to loopback and set
   `LOS_AUTH_INSECURE_LOCAL=1`. The default local origin is
   `http://127.0.0.1:8000`; override it with an explicit `http://localhost`,
   `http://127.0.0.1` or `http://[::1]` origin and port as needed. Do not expose
   this mode on a network interface.

| Method and path | Request | Result |
| --- | --- | --- |
| `POST /api/v1/auth/login` | JSON `{email,password}` | Identity and a fresh session cookie |
| `GET /api/v1/auth/me` | Session cookie | Current identity |
| `POST /api/v1/auth/logout` | Session cookie, `Origin`, `X-CSRF-Token` | `204`, revokes the current session and clears the cookie |

Identity contains `id`, `email`, `username`, `roles`, `permissions` and
`csrf_token`. The browser sends the cookie; application JavaScript should
keep the CSRF token in memory and send it in `X-CSRF-Token` on authenticated
mutations. Every mutation requires the matching `Origin`, even anonymous
sign-in. A valid existing cookie also requires its CSRF token when signing in
again. Do not persist passwords, session cookies or CSRF tokens in browser
storage.

The session cookie is `HttpOnly`, `Secure` (except explicit loopback mode),
host-only and `SameSite=Strict`. It expires after eight hours, without sliding
renewal, and PostgreSQL stores only a digest of the cookie value. Requests
re-read account and grant state; an absent, expired or revoked session returns
`401`, and blocked accounts or insufficient authority return `403`. Lending,
including portfolio aggregates, documents, audit, and the demo clock, requires
the active `admin` role. Public health contains only `status` and `db`.

Sign-in returns the same `401` response for invalid credentials and ineligible
accounts. PostgreSQL enforces 5 attempts per normalized account and 30 per
client IP (IPv6 `/64`) in each fixed five-minute window, including successful
attempts. Throttled calls return `429` and `Retry-After`. Behind a reverse
proxy, configure Uvicorn to accept forwarded client addresses only from trusted
proxy peers; do not accept arbitrary forwarding headers from clients. If
client IP forwarding is unavailable, callers behind a shared address also share
that throttle.
