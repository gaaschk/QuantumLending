<<<<<<< HEAD
# Deployment runbook (DRRP-enabled, release-agnostic)

This document describes how to deploy a release artifact to a host (Mac mini) in a way that is independent of the specific deployment target and includes a data-reversible rollback policy (DRRP).

## Release artifact model
- Artifacts are produced by GH Releases and include: code, deploy_manifest, and a database backup for that version.
- The artifact does not assume host OS specifics beyond what is declared in the manifest.
- The artifact contains a one-click deploy bootstrap script (one_click_deploy.sh).

## One-click deploy (Mac mini)
- Fetch the artifact from GitHub Releases (or a configured URL).
- Extract to /opt/quantumlending/releases/<version>.
- Create or reuse a Python virtual environment and install requirements.
- Update and load the launchd plist to point to the new release.
- Start the app via launchd and verify health.
- On success, keep the new release as the current; on failure, revert to old release using the rollback script.

## Canary deployment (optional)
- If enabled, deploy to a canary port first; run quick health checks; if healthy, switch the tunnel to point at the canary or roll forward as appropriate.

## Rollback policy (DRRP)
- Retain up to 3 recent releases as rollback targets (see deploy_manifest.yaml per artifact).
- Data reversibility gating: each release includes a reversible migrations flag and an associated backup.
- Rollback only possible if reversible; backups present.
- Admin UI shows rollout status and can trigger a rollback to any eligible version.
- Rollback procedure is defined in scripts/rollback_to_release.sh and in the deploy_manifest.

## Verification and runbooks
- Health checks on 8050; Cloudflare Access gate stays in front of public URL.
- Rollback can be executed with the rollback script using a historical version tag.
- All artifacts and backups are published through GH Releases.
=======
# QuantumLending deployment on kevins-mac-mini.local

This runbook deploys the FastAPI app from this repository to the home Mac mini over SSH.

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
>>>>>>> origin/main
# QuantumLending deployment on kevins-mac-mini.local

This runbook deploys the FastAPI app from this repository to the home Mac mini over SSH.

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
