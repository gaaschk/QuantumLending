#!/usr/bin/env bash
#
# deploy_mac_mini.sh — deploy QuantumLending to the home Mac mini.
#
# Run from the laptop (this repo). Connects to kevins-mac-mini.local over SSH
# (forcing IPv4: the mDNS IPv6 address currently yields "No route to host"),
# installs a release, creates/updates the dedicated venv, provisions the
# dedicated PostgreSQL role + database on the first run, (re)generates the
# launchd agents behind a wrapper that sources a chmod-600 env file, restarts
# the service, and verifies it.
#
# It never touches smart-ai-router (port 8001), the gbrain database, the
# existing com.kevingaasch.quantumlending / -tunnel launchd jobs, or any other
# service on the mini.
#
# Usage:
#   scripts/deploy_mac_mini.sh                 # deploy origin/main to tunnel origin port 8050
#   scripts/deploy_mac_mini.sh --port 8060     # alternate port (for isolated side-by-side testing)
#   scripts/deploy_mac_mini.sh --ref <sha>     # deploy a specific commit
#   scripts/deploy_mac_mini.sh --rollback      # point current at the previous release and restart
#
# Environment:
#   MINI_HOST   (default kevins-mac-mini.local)
#   MINI_PORT   (default 8050)

set -euo pipefail

MINI_HOST="${MINI_HOST:-kevins-mac-mini.local}"
MINI_PORT="${MINI_PORT:-8050}"
MINI_USER_HOME="/Users/kevingaasch"
REF="origin/main"
ROLLBACK=0
FORCE=0

usage() { sed -n '2,40p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }

while [ $# -gt 0 ]; do
  case "$1" in
    --host)  MINI_HOST="${2:?}"; shift 2 ;;
    --port)  MINI_PORT="${2:?}"; shift 2 ;;
    --ref)   REF="${2:?}"; shift 2 ;;
    --rollback) ROLLBACK=1; shift ;;
    --force) FORCE=1; shift ;;
    -h|--help) usage 0 ;;
    *) echo "Unknown argument: $1" >&2; usage 1 ;;
  esac
done

SSH_OPTS=(-4 -o BatchMode=yes -o ConnectTimeout=10)
ssh_mini() { ssh "${SSH_OPTS[@]}" "$MINI_HOST" "$@"; }

echo "==> [1/8] Preflight"
ssh_mini 'true' || { echo "ERROR: cannot ssh to $MINI_HOST (try: ssh -4 $MINI_HOST)" >&2; exit 1; }
if [ "$(ssh_mini 'lsof -iTCP:'"$MINI_PORT"' -sTCP:LISTEN -P -n >/dev/null 2>&1 && echo taken || echo free')" = "taken" ]; then
  if [ "$FORCE" = "1" ]; then
    echo "WARN: port $MINI_PORT is already listening; continuing (--force)."
  else
    echo "ERROR: port $MINI_PORT is already in use on the mini. Pick another with --port (see docs/deployment.md)." >&2
    exit 1
  fi
fi

if [ "$ROLLBACK" = "1" ]; then
  echo "==> Rolling back to the previous release"
  ssh_mini 'bash -s' <<'REMOTE'
set -euo pipefail
R="$HOME/quantumlending"
[ -f "$R/current" ] || { echo "no current symlink"; exit 1; }
CUR="$(readlink "$R/current")"
PREV="$(ls -1t "$R/releases" | awk -v cur="$(basename "$CUR")" '$0 != cur {print $0; exit}')"
[ -n "$PREV" ] || { echo "no previous release"; exit 1; }
ln -sfn "$R/releases/$PREV" "$R/current"
UID_R="$(id -u)"
launchctl kickstart -k "gui/$UID_R/com.gaasch.quantumlending"
echo "rolled back: $CUR -> $R/releases/$PREV"
REMOTE
  echo "==> Done. Verify after ~3s with: ssh -4 $MINI_HOST 'curl -s http://127.0.0.1:$MINI_PORT/api/v1/health'"
  exit 0
fi

echo "==> [2/8] Resolve release ref ($REF)"
GIT="git -C $(pwd)"
$GIT fetch -q origin main
SHA="$($GIT rev-parse "$REF")"
SHORT="${SHA:0:10}"
echo "    release sha: $SHA"

echo "==> [3/8] Upload release to $MINI_HOST"
RELEASE_REMOTE="$MINI_USER_HOME/quantumlending/releases/$SHA"
ssh_mini "mkdir -p '$RELEASE_REMOTE' && cd '$RELEASE_REMOTE' && find . -mindepth 1 -maxdepth 1 -exec rm -rf {} +" 2>/dev/null || true
$GIT archive "$SHA" | ssh "${SSH_OPTS[@]}" "$MINI_HOST" "tar -x -C '$RELEASE_REMOTE'"
echo "    uploaded $SHORT"

echo "==> [4/8] Install/update venv on the mini"
ssh_mini 'bash -s' <<REMOTE
set -euo pipefail
R="$MINI_USER_HOME/quantumlending"
RELEASE="$RELEASE_REMOTE"
mkdir -p "\$R"/{releases,logs,backups,scripts,run,data}
if [ ! -x "\$R/venv/bin/python" ]; then
  /opt/homebrew/bin/python3.14 -m venv "\$R/venv"
fi
"\$R/venv/bin/pip" install -q -r "\$RELEASE/requirements.txt"
REMOTE

echo "==> [5/8] Provision env file + PostgreSQL role/database (first run only)"
ssh_mini 'bash -s' <<REMOTE
set -euo pipefail
R="$MINI_USER_HOME/quantumlending"
# Resolve psql (opt keg path is what exists on this mini; fall back to PATH).
PSQL=""
for c in /opt/homebrew/opt/postgresql@16/bin/psql /usr/local/opt/postgresql@16/bin/psql; do
  if [ -x "\$c" ]; then PSQL="\$c"; break; fi
done
if [ -z "\$PSQL" ] && command -v psql >/dev/null 2>&1; then PSQL="\$(command -v psql)"; fi
if [ -z "\$PSQL" ] || [ ! -x "\$PSQL" ]; then echo "ERROR: psql not found on mini" >&2; exit 1; fi

if [ ! -f "\$R/.env" ]; then
  DB_PW="\$(openssl rand -hex 24)"
  SECRET="\$(openssl rand -hex 32)"
  umask 077
  cat > "\$R/.env" <<EOF
# QuantumLending mini secrets. chmod 600. Never commit.
DATABASE_URL=postgresql://quantumlending:\$DB_PW@127.0.0.1:5432/quantumlending
SECRET_KEY=\$SECRET
LOS_DATA_DIR=\$R/data
LOS_SNAPSHOT=0
PORT=$MINI_PORT
EOF
  chmod 600 "\$R/.env"
  if [ "\$(\"\$PSQL\" -d postgres -tAc \"SELECT 1 FROM pg_roles WHERE rolname='quantumlending'\")" != "1" ]; then
    "\$PSQL" -d postgres -c "CREATE ROLE quantumlending LOGIN PASSWORD '\$DB_PW'"
    echo "    created role quantumlending"
  fi
  if [ "\$(\"\$PSQL\" -d postgres -tAc \"SELECT 1 FROM pg_database WHERE datname='quantumlending'\")" != "1" ]; then
    "\$PSQL" -d postgres -c "CREATE DATABASE quantumlending OWNER quantumlending"
    echo "    created database quantumlending"
  fi
else
  # Existing env; make sure the role/db exist without rotating the password.
  if [ "\$(\"\$PSQL\" -d postgres -tAc \"SELECT 1 FROM pg_roles WHERE rolname='quantumlending'\")" != "1" ]; then
    DB_PW="\$(sed -n 's/^DATABASE_URL=.*:\/\/quantumlending:\([^@]*\)@.*/\1/p' "\$R/.env")"
    "\$PSQL" -d postgres -c "CREATE ROLE quantumlending LOGIN PASSWORD '\$DB_PW'"
    echo "    created role quantumlending (password from existing env)"
  fi
  if [ "\$(\"\$PSQL\" -d postgres -tAc \"SELECT 1 FROM pg_database WHERE datname='quantumlending'\")" != "1" ]; then
    "\$PSQL" -d postgres -c "CREATE DATABASE quantumlending OWNER quantumlending"
    echo "    created database quantumlending"
  fi
fi
REMOTE

echo "==> [6/8] Point current -> release, write start wrapper + backup script + plists"
ssh_mini 'bash -s' <<REMOTE
set -euo pipefail
R="$MINI_USER_HOME/quantumlending"
RELEASE="$RELEASE_REMOTE"
ln -sfn "\$RELEASE" "\$R/current"

cat > "\$R/run/start.sh" <<WRAPPER
#!/bin/bash
# Generated by scripts/deploy_mac_mini.sh. Sources secrets, starts uvicorn.
set -a
. "\$R/.env"
set +a
cd "\$R/current" || exit 1
exec "\$R/venv/bin/python" -m uvicorn app.main:app \
  --host 127.0.0.1 \
  --port $MINI_PORT \
  --workers 1 \
  --proxy-headers \
  --forwarded-allow-ips 127.0.0.1
WRAPPER
chmod 700 "\$R/run/start.sh"

cp "\$RELEASE/scripts/backup_quantumlending.sh" "\$R/scripts/backup_quantumlending.sh"
chmod 700 "\$R/scripts/backup_quantumlending.sh"

mkdir -p "\$HOME/Library/LaunchAgents"
sed -e "s|__HOME__|\$HOME|g" -e "s|__PORT__|$MINI_PORT|g" \
  "\$RELEASE/deploy/com.gaasch.quantumlending.plist.template" \
  > "\$HOME/Library/LaunchAgents/com.gaasch.quantumlending.plist"
sed -e "s|__HOME__|\$HOME|g" \
  "\$RELEASE/deploy/com.gaasch.quantumlending-backup.plist.template" \
  > "\$HOME/Library/LaunchAgents/com.gaasch.quantumlending-backup.plist"
chmod 644 "\$HOME/Library/LaunchAgents/com.gaasch.quantumlending.plist" \
         "\$HOME/Library/LaunchAgents/com.gaasch.quantumlending-backup.plist"

# Alembic migrations, once they exist (tolerate absence for now).
if [ -f "\$RELEASE/alembic.ini" ]; then
  (cd "\$RELEASE" && "\$R/venv/bin/alembic" -c alembic.ini upgrade head)
  echo "    alembic upgrade head applied"
else
  echo "    no alembic.ini yet; skipping migrations"
fi
REMOTE

echo "==> [7/8] (Re)load launchd agents and restart"
ssh_mini 'bash -s' <<REMOTE
set -euo pipefail
U="\$(id -u)"

# If a legacy app job still owns the target port, fail safe instead of stealing it.
if launchctl print "gui/\$U/com.kevingaasch.quantumlending" >/dev/null 2>&1; then
  if lsof -iTCP:$MINI_PORT -sTCP:LISTEN -P -n | grep -q "com.kevingaasch.quantumlending\|uvicorn\|Python"; then
    echo "legacy app job appears active on target port $MINI_PORT; run scripts/takeover_from_legacy.sh first" >&2
    exit 20
  fi
fi

for LBL in com.gaasch.quantumlending com.gaasch.quantumlending-backup; do
  launchctl bootout "gui/\$U/\$LBL" 2>/dev/null || true
done
launchctl enable "gui/\$U/com.gaasch.quantumlending" 2>/dev/null || true
launchctl enable "gui/\$U/com.gaasch.quantumlending-backup" 2>/dev/null || true
launchctl bootstrap "gui/\$U" "\$HOME/Library/LaunchAgents/com.gaasch.quantumlending.plist"
launchctl bootstrap "gui/\$U" "\$HOME/Library/LaunchAgents/com.gaasch.quantumlending-backup.plist"
sleep 1
launchctl kickstart -k "gui/\$U/com.gaasch.quantumlending"
# Keep the newest 3 releases for rollback.
ls -1t "\$HOME/quantumlending/releases" | tail -n +4 | while read -r r; do
  rm -rf "\$HOME/quantumlending/releases/\$r"
done
REMOTE

echo "==> [8/8] Verify"
for i in $(seq 1 10); do
  CODE="$(ssh_mini "curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:$MINI_PORT/api/v1/health" || echo 000)"
  [ "$CODE" = "200" ] && break
  sleep 1
done
if [ "$CODE" != "200" ]; then
  echo "ERROR: /api/v1/health on $MINI_HOST:$MINI_PORT returned $CODE" >&2
  ssh_mini "tail -n 20 '$MINI_USER_HOME/quantumlending/logs/server.err' '$MINI_USER_HOME/quantumlending/logs/server.log'" >&2 || true
  exit 1
fi
echo "    origin health: HTTP $CODE"
ROOT_CODE="$(ssh_mini "curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:$MINI_PORT/")"
echo "    origin /: HTTP $ROOT_CODE"
ssh_mini "launchctl print gui/\$(id -u)/com.gaasch.quantumlending | sed -n '1,12p'"

echo ""
echo "==> Deployed $SHORT to $MINI_HOST:$MINI_PORT"
echo "    Origin (from the mini):    curl http://127.0.0.1:$MINI_PORT/  and  /api/v1/health"
echo "    Public (Cloudflare Access): https://quantumlending.kevingaasch.com (expect Access login/403 until takeover)"
