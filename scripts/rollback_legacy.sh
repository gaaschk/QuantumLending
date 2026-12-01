#!/usr/bin/env bash
#
# rollback_legacy.sh — roll the tunnel origin back to the legacy deployment.
#
# Re-enables and boots the pre-existing job com.kevingaasch.quantumlending
# (launchd plist still at ~/Library/LaunchAgents/..., release under
# ~/Library/Application Support/QuantumLending — both left in place by the
# takeover), and stops the new job com.gaasch.quantumlending so the Cloudflare
# tunnel at https://quantumlending.kevingaasch.com keeps serving something.
#
# The tunnel job com.kevingaasch.quantumlending-tunnel is never touched.
#
# Usage (run from the laptop):
#   scripts/rollback_legacy.sh --dry-run   # show what would happen
#   scripts/rollback_legacy.sh             # perform the rollback
#
# To come back to the new pipeline afterwards:
#   scripts/deploy_mac_mini.sh --port 8050 --force
#
# NOTE: /bin/launchctl on macOS interprets "=" (history/equals expansion) in
# some shells; we always invoke it via an explicit `bash -c` on the mini.

set -euo pipefail

MINI_HOST="${MINI_HOST:-kevins-mac-mini.local}"
LEGACY_LABEL="com.kevingaasch.quantumlending"
NEW_LABEL="com.gaasch.quantumlending"
DRY_RUN=0
[ "${1:-}" = "--dry-run" ] && DRY_RUN=1

SSH_OPTS=(-4 -o BatchMode=yes -o ConnectTimeout=10)
ssh_mini() { ssh "${SSH_OPTS[@]}" "$MINI_HOST" "$@"; }

run() {
  if [ "$DRY_RUN" = "1" ]; then
    echo "DRY-RUN: $*"
  else
    ssh_mini 'bash -c '"$(printf '%q' "$*")"
  fi
}

echo "==> Rollback to the legacy deployment on 127.0.0.1:8050"
echo "==> 1. Stop and unload the new job ($NEW_LABEL)"
run "launchctl bootout gui/\$(id -u)/$NEW_LABEL 2>/dev/null || true"

echo "==> 2. Re-enable and load the legacy job ($LEGACY_LABEL)"
run "launchctl enable gui/\$(id -u)/$LEGACY_LABEL"
run "launchctl bootstrap gui/\$(id -u) \$HOME/Library/LaunchAgents/com.kevingaasch.quantumlending.plist"

echo "==> 3. Kickstart the legacy job so it takes 8050 immediately"
run "launchctl kickstart -k gui/\$(id -u)/$LEGACY_LABEL"

if [ "$DRY_RUN" = "1" ]; then
  echo "==> Dry run complete (nothing changed)."
  exit 0
fi

echo "==> Verify"
sleep 2
ssh_mini 'lsof -iTCP:8050 -sTCP:LISTEN -P -n'
CODE="$(ssh_mini "curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8050/api/v1/health" || echo 000)"
echo "legacy origin /api/v1/health: HTTP $CODE"
echo "==> Rollback complete. Tunnel job untouched; public URL remains Access-gated."
