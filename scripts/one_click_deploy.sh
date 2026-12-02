#!/usr/bin/env bash
set -euo pipefail

ARTIFACT_URL="$1"  # URL to GitHub Release asset tarball
VERSION="$2"       # Version tag string (vX.Y.Z)
HOST="$3"          # mac mini host (e.g., kevins-mac-mini.local)
PORT="${4:-8050}"

SSH_CMD=(ssh -4 -o BatchMode=yes -o ConnectTimeout=8 "$HOST")
REMOTE_DIR="/opt/quantumlending/releases/$VERSION"

# 1) Download artifact
curl -L "$ARTIFACT_URL" -o release.tar.gz
rm -rf "$REMOTE_DIR"
mkdir -p "$REMOTE_DIR"

# 2) Extract
tar -xzf release.tar.gz -C "$REMOTE_DIR"

# 3) Install dependencies
$SSH_CMD -- "bash -s" <<'REMOTE'
set -euo pipefail
cd "$REMOTE_DIR"
if [ -f venv/bin/activate ]; then
  source venv/bin/activate
else
  python3 -m venv venv
  source venv/bin/activate
  pip install -r requirements.txt
fi
python -m app.main >/dev/null 2>&1 || true
REMOTE

# 4) Update LaunchAgent to point to new dir and restart
$SSH_CMD -- "bash -lc" <<'REMOTE'
set -e
PLIST="com.gaasch.quantumlending.plist"
PLIST_DIR="$HOME/Library/LaunchAgents"
if [ -f "$PLIST_DIR/$PLIST" ]; then
  echo "Reloading $PLIST"
  launchctl unload "$PLIST" || true
  launchctl load "$PLIST" || true
fi
Remote

# 5) Health check
$SSH_CMD -- "bash -lc" 'curl -s http://127.0.0.1:8050/api/v1/health' || true
