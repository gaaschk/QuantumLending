#!/usr/bin/env bash
#
# backup_quantumlending.sh — daily pg_dump of the quantumlending database.
#
# Reads DATABASE_URL from ~/quantumlending/.env (chmod 600), dumps to
# ~/quantumlending/backups/, and keeps the newest 14 backups. Logs to
# ~/quantumlending/logs/backup.log.
#
# Repo helper.
#
#   ~/quantumlending/scripts/backup_quantumlending.sh          # run once
#   launchctl start gui/$UID/com.gaasch.quantumlending-backup  # ad hoc
#
# The launchd agent com.gaasch.quantumlending-backup runs this every day at
# 03:15. It never touches gbrain or any other database.

set -euo pipefail

HOME_DIR="/Users/kevingaasch"
R="$HOME_DIR/quantumlending"
ENV_FILE="$R/.env"
BACKUP_DIR="$R/backups"
KEEP=14
LOG_FILE="$R/logs/backup.log"
STAMP="$(date +%Y%m%d_%H%M%S)"

# Pick a pg_dump. Homebrew postgresql@16 provides /opt/homebrew/opt/postgresql@16/bin/pg_dump,
# but `pg_dump` is not on the default PATH in launchd (no shell inheritance).
if [ -x /opt/homebrew/opt/postgresql@16/bin/pg_dump ]; then
  PG_DUMP=/opt/homebrew/opt/postgresql@16/bin/pg_dump
else
  PG_DUMP="$(command -v pg_dump)"
fi
[ -n "${PG_DUMP:-}" ] && [ -x "$PG_DUMP" ] || { echo "pg_dump not found" >&2; exit 1; }

mkdir -p "$BACKUP_DIR"
[ -f "$ENV_FILE" ] || { echo "no $ENV_FILE" >&2; exit 1; }

# Extract DATABASE_URL without echoing its contents.
DATABASE_URL="$(sed -n 's/^DATABASE_URL=//p' "$ENV_FILE" | head -n1)"
[ -n "$DATABASE_URL" ] || { echo "DATABASE_URL missing in $ENV_FILE" >&2; exit 1; }

OUT="$BACKUP_DIR/quantumlending_${STAMP}.sql"
"$PG_DUMP" "$DATABASE_URL" -Fc -f "$OUT" 2>>"$LOG_FILE"
chmod 600 "$OUT"

# Prune old backups.
ls -1t "$BACKUP_DIR"/quantumlending_*.sql 2>/dev/null | tail -n +$((KEEP + 1)) | while read -r old; do
  rm -f -- "$old"
done

echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] backup ok: $(basename "$OUT")" >>"$LOG_FILE"
