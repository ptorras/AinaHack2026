#!/usr/bin/env bash
# Run the whole web app for development: FastAPI backend (:8000, auto-reload) and Vite frontend
# (:5173, proxies /api to the backend). Ctrl-C stops everything.
#   scripts/dev.sh            backend + frontend
#   scripts/dev.sh --mock     also serve the extension mock form on :8080
#   SNAPSHOT=demo scripts/dev.sh   reset the vault to fixtures/vault/demo.json first
# The backend runs with DEV_MODE=true (/api/dev/* helpers, e.g. switching vault snapshots).
set -euo pipefail
set -m  # each background service gets its own process group, so cleanup can stop its children

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_PORT="${BACKEND_PORT:-8000}"
FRONTEND_PORT="${FRONTEND_PORT:-5173}"
MOCK_PORT="${MOCK_PORT:-8080}"

pids=()
cleanup() {
  trap - INT TERM EXIT
  local pid i
  for pid in ${pids[@]+"${pids[@]}"}; do kill -TERM -- "-$pid" 2>/dev/null || true; done
  # Give servers up to 5 s to shut down gracefully, then force-kill whatever is left.
  for i in $(seq 25); do
    local alive=0
    for pid in ${pids[@]+"${pids[@]}"}; do kill -0 -- "-$pid" 2>/dev/null && alive=1; done
    [ "$alive" = 0 ] && return
    sleep 0.2
  done
  for pid in ${pids[@]+"${pids[@]}"}; do kill -KILL -- "-$pid" 2>/dev/null || true; done
}
trap cleanup INT TERM EXIT

# Prefix each line of a command's output with a coloured tag.
run() {
  local name=$1 color=$2; shift 2
  ( "$@" 2>&1 | sed -u "s/^/$(printf '\033[%sm[%s]\033[0m ' "$color" "$name")/" ) &
  pids+=($!)
}

for port in "$BACKEND_PORT" "$FRONTEND_PORT"; do
  if lsof -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
    echo "Port $port is already in use. Stop the other process or set BACKEND_PORT/FRONTEND_PORT." >&2
    exit 1
  fi
done

[ -d "$ROOT/src/backend/.venv" ] && [ -d "$ROOT/src/frontend/node_modules" ] || {
  echo "Dependencies missing: run 'make setup' first." >&2; exit 1; }

if [[ -n "${SNAPSHOT:-}" ]]; then
  (cd "$ROOT/src/backend" && uv run python -m app.vault.snapshots "$SNAPSHOT")
fi

run backend 36 bash -c "cd '$ROOT/src/backend' && DEV_MODE=true exec uv run uvicorn app.main:app --reload --port $BACKEND_PORT"
run frontend 35 bash -c "cd '$ROOT/src/frontend' && VITE_API_URL=http://localhost:$BACKEND_PORT exec npm run dev -- --port $FRONTEND_PORT --strictPort"
if [[ "${1:-}" == "--mock" ]]; then
  run mock 33 python3 -m http.server -d "$ROOT/src/extension/mock-form" "$MOCK_PORT"
fi

echo "UI: http://localhost:$FRONTEND_PORT   API docs: http://localhost:$BACKEND_PORT/docs"
# Stop everything as soon as any service exits (bash 3.2 on macOS has no `wait -n`).
while true; do
  for pid in "${pids[@]}"; do
    kill -0 "$pid" 2>/dev/null || { echo "A service exited; stopping the rest." >&2; exit 1; }
  done
  sleep 1
done
