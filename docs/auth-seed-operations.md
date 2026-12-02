# Provision the initial administrator

Run the seed once as a separate operator action. It is not an application
startup hook, a deployment step, or a password reset command.

## Before running

1. From the repository root, activate the project's Python environment. Set
   `DATABASE_URL` explicitly through the approved secret injection mechanism.
   Verify the intended host, database, and environment without printing the
   credential. Use an individually attributable operator identity with only
   the privileges needed to read and insert auth rows and lock the existing
   catalog/account rows. PostgreSQL requires `UPDATE` on at least one column
   per locked table (`roles`, `permissions`, and `users`), even though the
   seed never updates those rows. Do not use a superuser or share the app's
   runtime identity. Use verified TLS for remote PostgreSQL.
2. Confirm that the reviewed auth migration was applied separately.
   Run `python -m alembic heads`, `python -m alembic current`, and
   `python -m alembic check` against that database. Expect one head on the
   chain `0001_baseline -> 0002_auth_rbac` and no schema drift. If the database
   has an unknown or divergent draft revision, stop. Do not stamp it or seed
   over it. Coordinate an approved reconciliation and backup first.
3. In a trusted credential environment, generate a unique random password
   using your organization's password manager and securely deliver it to the
   named administrator. Use a reviewed Argon2 implementation to generate an
   Argon2id v19 PHC string with a random salt, preferably with
   `m=65536,t=3,p=1`. The seed accepts 19,456–262,144 KiB, 2–10 passes, 1–8
   lanes, a 16–32 byte salt, and a 32-byte digest. The caller is responsible
   for generating the hash from the intended password, not merely supplying
   a string that has the right format. Future login and recovery must verify
   and produce this PHC format; this seed does not implement login.
4. Put the encoded hash in an approved, access-controlled secret store for
   provisioning. Stream just the hash (optionally followed by one newline)
   from that store into stdin. Do not put the password or hash in arguments,
   shell history, application configuration, CI logs, tickets, or source
   control. Disable shell tracing and confirm application and PostgreSQL
   logging do not record bound parameter values during provisioning.

## Run

Use the secret store's read command in place of the illustrative
`approved-secret-reader` below. Run in a shell with pipeline failure
reporting enabled, such as Bash with `set -o pipefail`.

```sh
approved-secret-reader auth/bootstrap-admin-phc |
  python -m scripts.auth_seed --email '<administrator email>' --username '<administrator username>'
```

Check the exit status. On a clean database, expect
`Administrator created. Baseline RBAC rows added: 19.` Confirm the stored
identity, active/unlocked status, and direct `admin` grant without selecting
`hashed_password`. When login is enabled, verify sign-in through the normal
application flow. Record operator, target environment, account UUID, time,
and outcome in the change record. Retire the provisioning hash according to
secret retention policy; the password stays with the administrator.

The seed creates the following baseline. It does not grant editor or viewer to
any account. The six permission keys come from the published schema handoff;
the older seven-permission draft does not define the baseline.

| Role | Permissions |
| --- | --- |
| `admin` | `read_users`, `write_users`, `delete_users`, `assign_roles`, `read_permissions`, `write_permissions` |
| `editor` | `read_users`, `read_permissions` |
| `viewer` | `read_users`, `read_permissions` |

Editor is intentionally read-only until the user-management API defines and
enforces which fields and accounts `write_users` can modify. The seed does
not add grants to occupied roles, remove unexpected grants, reactivate
disabled catalog entries, or alter unrelated roles and permissions.

## Retry and recovery

- A retry for the same active, unlocked, undeleted identity with its existing
  direct `admin` grant does not update its password, identity, or grant. Email
  comparison is case-insensitive; username comparison is exact. A mismatch,
  ineligible account, revoked admin grant, or unsafe catalog change causes the
  transaction to roll back. An unchanged result does not prove that the supplied
  hash matches the stored credential. Do not rerun the seed to create a
  replacement administrator; use your access-recovery process.
- For a lost password, use an approved account recovery flow once available.
  Until then, escalate to the access owner for an audited, two-person
  maintenance operation. Verify the target by user UUID and review its
  status and grants before changing anything. Generate a fresh hash outside
  the database; scope a parameterized, transactional password update to that
  account only, and update `last_password_reset` and `updated_at`. Revoke
  active sessions and invalidate credential/authorization caches if those
  services are enabled. Do not unlock, reactivate, restore, or re-grant access
  as part of a password change without separate approval.
- If an identity, grant, or migration history is in dispute, stop and
  investigate. Do not delete accounts, modify grant tables, or downgrade the
  migration just to make the seed succeed.
