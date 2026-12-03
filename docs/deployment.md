# QuantumLending deployment on kevins-mac-mini.local

This runbook deploys the FastAPI app from this repository to the home Mac mini over SSH.

## Version tags and releases

Versions use `MAJOR.MINOR.BUILD` with a `v` prefix in Git. Every update to
`main` (normally a PR merge) creates a build tag, starting at `v0.0.1` if
there are no version tags. It does not publish a GitHub Release. For squash
or rebase merges, the tag points to the resulting tip of that update. Keep
three-part version tags reserved for this workflow.

To publish, wait for the build tag, then open **Actions → CI Release → Run
workflow**, select `main`, and choose **minor** or **major**. From
`v1.4.12`, **minor** produces `v1.5.0` and **major** produces
`v2.0.0`. The workflow tests the selected `main` snapshot and attaches its
archive to the new release. If `main` advances before tagging, start a new
release run so you publish the new tip. A release does not deploy the app.
Use the same run's **Re-run failed jobs** if publishing fails after tagging.

## Current production topology (as of 2026-12-01)

```
Browser
  -> https://quantumlending.kevingaasch.com
  -> Cloudflare Access gate (expected public behavior: 302 to Access login or 403)
  -> cloudflared launchd job (unchanged): com.kevingaasch.quantumlending-tunnel
  -> origin: http://127.0.0.1:8050
  -> app launchd job (new): com.gaasch.quantumlending
```

Constraints enforced by this setup:

- Do **not** change or restart `com.kevingaasch.quantumlending-tunnel`, cloudflared config, DNS, or Cloudflare Access from this deployment pipeline.
- The app binds to `127.0.0.1` only, so there is no LAN bypass around Access.
- `uvicorn` runs with `--proxy-headers --forwarded-allow-ips 127.0.0.1`.
- Never touch smart-ai-router (`:8001`) or the `gbrain` Postgres database.

## Mini inventory summary (read-only)

From `ssh -4 kevins-mac-mini.local` on 2026-12-01:

- macOS `26.5` (build `25F71`)
- Python: `/usr/bin/python3` = `3.9.6`, Homebrew `/opt/homebrew/bin/python3.14` = `3.14.6`
- PostgreSQL: Homebrew `postgresql@16`, `psql` version `16.15`, server listening on `127.0.0.1:5432` and `[::1]:5432`
- Tunnel ingress: `~/Library/Application Support/QuantumLending/tunnel/config.yml` maps `quantumlending.kevingaasch.com` to `http://127.0.0.1:8050`
- Existing services observed: smart-ai-router (`*:8001`), legacy QuantumLending app (`127.0.0.1:8050` before takeover), cloudflared tunnel job, plus unrelated local services

## Existing deployment found (legacy)

A pre-existing deployment was present before this task:

- launchd app job: `com.kevingaasch.quantumlending`
- launchd tunnel job: `com.kevingaasch.quantumlending-tunnel`
- legacy release root: `~/Library/Application Support/QuantumLending/releases/e1bcc096d3cc05a42fa1a5224ed8204d8694d7ea`
- legacy logs: `~/Library/Application Support/QuantumLending/logs/`
- legacy tunnel config: `~/Library/Application Support/QuantumLending/tunnel/config.yml`
- legacy app plist: `~/Library/LaunchAgents/com.kevingaasch.quantumlending.plist`

Legacy app env/secrets location:

- No separate `.env` file was discovered under `~/Library/Application Support/QuantumLending`.
- The legacy plist contains only non-secret app env (`LOS_DATA_DIR`, `LOS_SNAPSHOT`) and no Postgres settings.

Postgres usage in the legacy release:

- Searching the legacy release files found no Postgres client config (`DATABASE_URL`, SQLAlchemy/psycopg usage, etc.).
- Legacy app appears to be in-memory + local data dir only.

During takeover, the legacy job plist is backed up to:

- `~/quantumlending/backups/legacy-launchd/com.kevingaasch.quantumlending.plist.bak`
- plus state snapshot: `~/quantumlending/backups/legacy-launchd/legacy-snapshot.txt`

`~/Library/Application Support/QuantumLending` is intentionally left untouched for rollback.

## Files and directories created by this deployment

On the mini (`/Users/kevingaasch/quantumlending`):

- `releases/<git-sha>/` extracted release
- `current -> releases/<git-sha>` symlink
- `venv/` dedicated Python environment
- `.env` (chmod `600`) with app/database secrets
- `run/start.sh` wrapper that sources `.env` then starts uvicorn
- `logs/` service + backup logs
- `backups/` pg_dump archives (`N=14` retained)
- `scripts/backup_quantumlending.sh`

LaunchAgents installed:

- `~/Library/LaunchAgents/com.gaasch.quantumlending.plist`
- `~/Library/LaunchAgents/com.gaasch.quantumlending-backup.plist`

## One-time setup (already baked into deploy script)

The deploy script creates if missing:

- Postgres role `quantumlending` with random generated password
- Postgres database `quantumlending` owned by role `quantumlending`

It does not alter other roles/databases.

## Deploy from laptop

From this repo root:

```bash
# Deploy default ref origin/main to tunnel origin 127.0.0.1:8050
scripts/deploy_mac_mini.sh

# Deploy a specific ref (recommended for PR verification)
scripts/deploy_mac_mini.sh --ref <sha>
```

Notes:

- Script always SSHes with IPv4 (`-4`) because the mini's mDNS IPv6 route may fail (`No route to host`).
- If `alembic.ini` exists in the release, it runs `alembic upgrade head`; otherwise migrations are skipped cleanly.

## One-time takeover from legacy app job to new app job on 8050

The user chose to replace the legacy app while keeping the tunnel unchanged.

Run once from laptop:

```bash
scripts/takeover_from_legacy.sh --ref <sha>
```

What it does:

1. Records legacy job state (`launchctl print`) and backs up the legacy plist under `~/quantumlending/backups/legacy-launchd/`
2. Stops + disables only `com.kevingaasch.quantumlending`
3. Verifies `127.0.0.1:8050` is free
4. Deploys + starts `com.gaasch.quantumlending` on `127.0.0.1:8050`

What it does **not** do:

- It does not touch `com.kevingaasch.quantumlending-tunnel`
- It does not modify tunnel config, DNS, or Cloudflare Access

## Verify service and Access behavior

### Origin checks (on mini)

```bash
ssh -4 kevins-mac-mini.local 'curl -s http://127.0.0.1:8050/api/v1/health'
ssh -4 kevins-mac-mini.local 'lsof -iTCP:8050 -sTCP:LISTEN -P -n'
ssh -4 kevins-mac-mini.local 'launchctl print gui/$(id -u)/com.gaasch.quantumlending | head -40'
```

Expected:

- health endpoint returns JSON with status `ok`
- listener is on `127.0.0.1:8050` (or `localhost`) only

### Restart check

```bash
ssh -4 kevins-mac-mini.local 'launchctl kickstart -k gui/$(id -u)/com.gaasch.quantumlending'
ssh -4 kevins-mac-mini.local 'curl -s http://127.0.0.1:8050/api/v1/health'
```

### Public URL check (from laptop, do not bypass Access)

```bash
curl -sI https://quantumlending.kevingaasch.com/
```

Expected: Cloudflare Access response (typically `302` redirect to Access login or `403`), not direct app content.

## Backup and restore

### Backup schedule

`com.gaasch.quantumlending-backup` runs daily at **03:15 local**:

- Script: `~/quantumlending/scripts/backup_quantumlending.sh`
- Output: `~/quantumlending/backups/quantumlending_YYYYmmdd_HHMMSS.sql`
- Retention: last 14 files

Manual run:

```bash
ssh -4 kevins-mac-mini.local 'launchctl start gui/$(id -u)/com.gaasch.quantumlending-backup'
```

### Restore

Pick backup file and restore:

```bash
ssh -4 kevins-mac-mini.local '
  /opt/homebrew/opt/postgresql@16/bin/pg_restore \
    --clean --if-exists --no-owner --dbname="$(sed -n "s/^DATABASE_URL=//p" ~/quantumlending/.env | head -n1)" \
    ~/quantumlending/backups/quantumlending_YYYYmmdd_HHMMSS.sql
'
```

Then restart app:

```bash
ssh -4 kevins-mac-mini.local 'launchctl kickstart -k gui/$(id -u)/com.gaasch.quantumlending'
```

## Rollback paths

### A) Rollback to previous new release (same pipeline)

```bash
scripts/deploy_mac_mini.sh --rollback
```

### B) Rollback to legacy deployment (serving tunnel origin 8050)

Dry-run only (recommended first):

```bash
scripts/rollback_legacy.sh --dry-run
```

Actual rollback:

```bash
scripts/rollback_legacy.sh
```

This stops `com.gaasch.quantumlending`, re-enables + boots legacy `com.kevingaasch.quantumlending`, and leaves the tunnel job untouched.

## Troubleshooting

### Service won't start

```bash
ssh -4 kevins-mac-mini.local 'tail -n 80 ~/quantumlending/logs/server.err ~/quantumlending/logs/server.log'
```

### launchd state

```bash
ssh -4 kevins-mac-mini.local 'launchctl print gui/$(id -u)/com.gaasch.quantumlending | sed -n "1,80p"'
ssh -4 kevins-mac-mini.local 'launchctl print-disabled gui/$(id -u) | grep -E "quantumlending"'
```

### Check tunnel remains untouched

```bash
ssh -4 kevins-mac-mini.local 'launchctl print gui/$(id -u)/com.kevingaasch.quantumlending-tunnel | sed -n "1,40p"'
```

### Verify non-interference with smart-ai-router / gbrain

```bash
ssh -4 kevins-mac-mini.local 'lsof -iTCP:8001 -sTCP:LISTEN -P -n'
ssh -4 kevins-mac-mini.local '/opt/homebrew/opt/postgresql@16/bin/psql -d postgres -Atc "select datname from pg_database order by 1"'
```

## One-time PostgreSQL lending cutover

Use the maintained updater in `scripts/update-release` on the Mini. The first
release with migration `0006_lending_state` must be deployed with
`--allow-migrations`. While the old app is still active, the updater requires
an administrator to check the authenticated portfolio summary. Proceed only
when it is empty and the app is idle. A PostgreSQL dump cannot recover the old
app's memory, and the optional legacy snapshot does not capture the full state.
If legacy data must be kept, export and reconcile it before restarting. The
migration itself starts a new, empty PostgreSQL portfolio.

Once the database-backed release is live, public health advertises
`lending_storage: postgresql` only when its singleton table is available. The
updater can then restart without an empty portfolio. It still verifies the
release digest, stages tests, validates a PostgreSQL backup, checks migrations,
and checks health after restart. Do not roll back to an in-memory release after
persistent lending writes have been made; use a planned database restore or
a forward fix instead.
