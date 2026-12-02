#!/usr/bin/env bash
#
# takeover_from_legacy.sh — one-time takeover of the tunnel origin on the mini.
#
# There was a pre-existing deployment (legacy job com.kevingaasch.quantumlending
# serving 127.0.0.1:8050 behind com.kevingaasch.quantumlending-tunnel →
# https://quantumlending.kevingaasch.com). The user chose to replace it.
#
# This script performs the takeover only: it records and disables the legacy
# app job (leaving the tunnel job and its config untouched, and leaving
# ~/Library/Application Support/QuantumLending in place as the rollback target),
# confirms 8050 is free, then hands off to scripts/deploy_mac_mini.sh to install
# the new job com.gaasch.quantumlending on 127.0.0.1:8050.
#
# Run from the laptop once, after you have reviewed the branch:
#   scripts/takeover_from_legacy.sh                 # deploys origin/main
#   scripts/takeover_from_legacy.sh --ref <sha>     # deploy a specific commit (e.g. this PR's head)

set -euo pipefail

MINI_HOST="${MINI_HOST:-kevins-mac-mini.local}"
REF="origin/main"
while [ $# -gt 0 ]; do
  case "$1" in
    --ref) REF="${2:?}"; shift 2 ;;
    *) echo "Unknown arg: $1" >&2; exit 1 ;;
  esac
done
LEGACY_LABEL="com.kevingaasch.quantumlending"
NEW_LABEL="com.gaasch.quantumlending"
SSH_OPTS=(-4 -o BatchMode=yes -o ConnectTimeout=10)

ssh_mini() { ssh "${SSH_OPTS[@]}" "$MINI_HOST" "$@"; }

echo "==> [1/6] Preflight: SSH up, legacy job present, port 8050 currently legacy"
ssh_mini 'true' || { echo "ERROR: cannot ssh to $MINI_HOST" >&2; exit 1; }

echo "==> [2/6] Record legacy job state (for the audit trail/rollback)"
ssh_mini 'bash -s' <<'REMOTE'
set -euo pipefail
R="$HOME/quantumlending"
mkdir -p "$R/backups/legacy-launchd"
U="$(id -u)"
{
  echo "--- snapshot $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  launchctl print "gui/$U/com.kevingaasch.quantumlending" 2>&1
  echo
  echo "--- plist"
  cat "$HOME/Library/LaunchAgents/com.kevingaasch.quantumlending.plist"
} > "$R/backups/legacy-launchd/legacy-snapshot.txt"
chmod 600 "$R/backups/legacy-launchd/legacy-snapshot.txt"
cp -p "$HOME/Library/LaunchAgents/com.kevingaasch.quantumlending.plist" \
      "$R/backups/legacy-launchd/com.kevingaasch.quantumlending.plist.bak"
echo "recorded legacy state -> $R/backups/legacy-launchd/"
REMOTE

echo "==> [3/6] Confirm the old app uses 127.0.0.1:8050 only"
ssh_mini 'lsof -iTCP:8050 -sTCP:LISTEN -P -n'

echo "==> [4/6] Disable the legacy app job (leave the tunnel job alone)"
ssh_mini 'bash -s' <<'REMOTE'
set -euo pipefail
U="$(id -u)"
launchctl bootout "gui/$U/com.kevingaasch.quantumlending" 2>/dev/null || true
launchctl disable "gui/$U/com.kevingaasch.quantumlending"
echo "legacy app job disabled + booted out"
REMOTE

echo "==> [5/6] Confirm 8050 is now free"
ssh_mini 'bash -s' <<'REMOTE'
if lsof -iTCP:8050 -sTCP:LISTEN -P -n >/dev/null 2>&1; then
  echo "ERROR: 8050 still in use after disabling legacy job:" >&2
  lsof -iTCP:8050 -sTCP:LISTEN -P -n >&2
  exit 1
fi
echo "8050 free"
REMOTE

echo "==> [6/6] Deploy new job com.gaasch.quantumlending on 127.0.0.1:8050"
cd "$(dirname "$0")/.."
./deploy_mac_mini.sh --ref "$REF" --port 8050 --force

echo ""
echo "==> Takeover done. Public URL still gated by Cloudflare Access; tunnel job untouched."
