#!/usr/bin/env bash
set -euo pipefail

TARGET_VERSION="$1"  # e.g., v1.2.3
CURRENT_VERSION="${2:-latest}"

# Simple placeholder rollback: verify backup exist, copy back, restart
BACKUP_DIR="$HOME/quantumlending/backups"
RELEASE_DIR="/opt/quantumlending/releases/$TARGET_VERSION"

if [ ! -d "$BACKUP_DIR/$TARGET_VERSION" ]; then
  echo "No backup found for $TARGET_VERSION in $BACKUP_DIR" >&2
  exit 1
fi

# Stop current service
launchctl unload "gui/$(id -u)/com.gaasch.quantumlending" || true
# Restore database from backup if available (psql restore command can be added here)
# Move release dir back into place as active
# This is a scaffolding script; actual details depend on your environment

echo "Rollback prepared from $TARGET_VERSION (backup present)"
