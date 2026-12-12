#!/usr/bin/env bash
# Run the whole web app for development: FastAPI backend (:8000, auto-reload) and Vite frontend
# (:5173, proxies /api to the backend). Ctrl-C stops everything.
#   scripts/dev.sh            backend + frontend
#   scripts/dev.sh --mock     also serve the extension mock form on :8080
#   scripts/dev.sh --desktop  also open the app in the Electron shell once the frontend is up;
#                             closing its window stops everything
#   scripts/dev.sh --word     also serve the app over HTTPS on :5174 for the Word add-in (#106);
#                             skipped with a hint if `make word-cert` hasn't made the certificate
#   SNAPSHOT=demo scripts/dev.sh   reset the vault to fixtures/vault/demo.json first
# The backend runs with DEV_MODE=true (/api/dev/* helpers, e.g. switching vault snapshots).
set -euo pipefail
set -m  # each background service gets its own process group, so cleanup can stop its children

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_PORT="${BACKEND_PORT:-8000}"
FRONTEND_PORT="${FRONTEND_PORT:-5173}"
MOCK_PORT="${MOCK_PORT:-8080}"
WORD_PORT="${WORD_PORT:-5174}"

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

mock=0 desktop=0 word=0
for arg in "$@"; do
  case "$arg" in
    --mock) mock=1 ;;
    --desktop) desktop=1 ;;
    --word) word=1 ;;
    *) echo "Unknown option: $arg" >&2; exit 1 ;;
  esac
done

if [[ "$word" == 1 && ! -f "$ROOT/src/word-addin/certs/localhost.crt" ]]; then
  echo "Word add-in: no HTTPS certificate, so :$WORD_PORT is not served. Run 'make word-cert' once." >&2
  word=0
fi

ports=("$BACKEND_PORT" "$FRONTEND_PORT")
[[ "$word" == 1 ]] && ports+=("$WORD_PORT")
for port in "${ports[@]}"; do
  if lsof -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
    echo "Port $port is already in use. Stop the other process or set BACKEND_PORT/FRONTEND_PORT/WORD_PORT." >&2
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
if [[ "$mock" == 1 ]]; then
  run mock 33 python3 -m http.server -d "$ROOT/src/extension/mock-form" "$MOCK_PORT"
fi

if [[ "$word" == 1 ]]; then
  # The same app over HTTPS: Word's task pane loads https://localhost:$WORD_PORT/?host=word.
  run word 34 bash -c "cd '$ROOT/src/frontend' && VITE_HTTPS=1 VITE_API_URL=http://localhost:$BACKEND_PORT exec npx vite --port $WORD_PORT --strictPort --bypass-lock"
fi

echo "UI: http://localhost:$FRONTEND_PORT   API docs: http://localhost:$BACKEND_PORT/docs"
[[ "$word" == 1 ]] && echo "Word add-in: https://localhost:$WORD_PORT/?host=word (in Word: Inici → Aina)"

if [[ "$desktop" == 1 ]]; then
  [ -d "$ROOT/src/desktop/node_modules/electron/dist" ] ||
    (cd "$ROOT/src/desktop" && npm install --no-audit --no-fund)
  # Open the window only once Vite answers, so it doesn't load an error page.
  for _ in $(seq 120); do
    curl -sf -o /dev/null "http://localhost:$FRONTEND_PORT" && break
    sleep 0.5
  done
  run desktop 32 bash -c "cd '$ROOT/src/desktop' && APP_URL=http://localhost:$FRONTEND_PORT AINA_QUIT_ON_CLOSE=1 exec npm start"
fi
# Stop everything as soon as any service exits (bash 3.2 on macOS has no `wait -n`).
while true; do
  for pid in "${pids[@]}"; do
    kill -0 "$pid" 2>/dev/null || { echo "A service exited; stopping the rest." >&2; exit 1; }
  done
  sleep 1
done
