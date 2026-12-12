#!/usr/bin/env bash
# Start the API and the frontend together for local development.
# Usage: ./scripts/dev.sh   (Ctrl-C stops both)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [[ -z "${VIRTUAL_ENV:-}" ]]; then
  echo "Activate a virtualenv first: source .venv/bin/activate" >&2
  exit 1
fi

cleanup() {
  echo "stopping..."
  kill 0 2>/dev/null || true
}
trap cleanup EXIT INT TERM

(
  cd "$ROOT/backend"
  alembic upgrade head
  exec uvicorn app.main:app --reload --port 8000
) &

(
  cd "$ROOT/frontend"
  [[ -d node_modules ]] || npm install
  exec npm run dev
) &

wait
