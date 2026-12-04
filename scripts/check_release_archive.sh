#!/usr/bin/env bash
set -euo pipefail

archive=${1:?Usage: check_release_archive.sh RELEASE.tar.gz}
constraints="$(cd "$(dirname "$0")/.." && pwd)/constraints.txt"
work=$(mktemp -d)
canary_pid=
cleanup() {
  if [[ -n "$canary_pid" ]]; then
    kill "$canary_pid" 2>/dev/null || true
    wait "$canary_pid" 2>/dev/null || true
  fi
  rm -rf "$work"
}
trap cleanup EXIT

mkdir "$work/release"
tar -xzf "$archive" -C "$work/release"
root="$work/release"
if [[ ! -f "$root/requirements.txt" ]]; then
  # Also accept archives with one enclosing release directory.
  entries=("$root"/*)
  if [[ ${#entries[@]} -eq 1 && -d "${entries[0]}" ]]; then
    root="${entries[0]}"
  fi
fi
if [[ ! -f "$root/requirements.txt" || ! -f "$root/app/main.py" ]]; then
  echo "Release archive must contain requirements.txt and app/main.py." >&2
  exit 1
fi

python -m venv "$work/venv"
python="$work/venv/bin/python"
cd "$root"
# Older published archives predate the compatibility constraint.
"$python" -m pip install -c "$constraints" -r requirements.txt
"$python" -m pip check

port=${CANARY_PORT:-8051}
# This is a liveness check. The PostgreSQL migration workflow covers DB readiness.
DATABASE_URL=postgresql+psycopg://127.0.0.1:1/quantumlending \
  "$python" -m uvicorn app.main:app --host 127.0.0.1 --port "$port" --workers 1 --no-proxy-headers >"$work/uvicorn.log" 2>&1 &
canary_pid=$!
for attempt in {1..20}; do
  if ! kill -0 "$canary_pid" 2>/dev/null; then
    break
  fi
  if curl -fsS --max-time 2 "http://127.0.0.1:$port/api/v1/health" 2>/dev/null \
      | "$python" -c 'import json, sys; sys.exit(json.load(sys.stdin).get("status") != "ok")' 2>/dev/null; then
    echo "Release canary passed."
    exit 0
  fi
  sleep 1
done
cat "$work/uvicorn.log" >&2
echo "Release canary did not return a healthy response." >&2
exit 1
