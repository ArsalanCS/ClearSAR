#!/usr/bin/env bash
# ClearSAR launcher.
#
#   ./run.sh <colab-url>   Frontend connected to the Colab GPU server (real model).
#                          Saves the URL to clearsar-app/.env as VITE_API_URL.
#   ./run.sh               Same, reusing the URL already in clearsar-app/.env
#                          (asks for one if it is missing or not responding).
#   ./run.sh local         Backend on this machine (mock model, no GPU) + frontend.
#                          Uses port 8000, or the next free one (override: API_PORT=...).
#
# Start the Colab notebook first (backend/colab/README.md, cells 1-4) and copy the
# https://....trycloudflare.com URL it prints.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
APP="$ROOT/clearsar-app"
API="$ROOT/backend"
ENV_FILE="$APP/.env"
PORT_API="${API_PORT:-8000}"

blue() { printf '\033[1;34m%s\033[0m\n' "$*"; }
green() { printf '\033[1;32m%s\033[0m\n' "$*"; }
red() { printf '\033[1;31m%s\033[0m\n' "$*" >&2; }

need() { command -v "$1" >/dev/null 2>&1 || { red "Missing '$1'. $2"; exit 1; }; }
need node "Install Node.js 18+ (https://nodejs.org)."
need npm "Install Node.js 18+ (https://nodejs.org)."
need curl "Install curl."

health() {  # prints the health JSON and succeeds if the API answers
  curl -fsS --max-time 10 "${1%/}/api/health" 2>/dev/null
}

frontend_deps() {
  if [ ! -d "$APP/node_modules" ]; then
    blue "Installing frontend packages (first run)..."
    (cd "$APP" && npm install --no-fund --no-audit)
  fi
}

save_url() {  # write VITE_API_URL into clearsar-app/.env, keeping any other lines
  local url="$1"
  touch "$ENV_FILE"
  grep -v '^VITE_API_URL=' "$ENV_FILE" > "$ENV_FILE.tmp" || true
  echo "VITE_API_URL=$url" >> "$ENV_FILE.tmp"
  mv "$ENV_FILE.tmp" "$ENV_FILE"
}

# ------------------------------------------------------------------ local mode
if [ "${1:-}" = "local" ]; then
  PY=""
  for c in python3.11 python3.12 python3.13 python3; do
    if command -v "$c" >/dev/null 2>&1; then PY="$c"; break; fi
  done
  [ -n "$PY" ] || { red "Python 3.11+ not found."; exit 1; }

  if [ ! -d "$API/.venv" ]; then
    blue "Creating backend virtual environment..."
    "$PY" -m venv "$API/.venv"
  fi
  if [ ! -f "$API/.venv/.deps-ok" ] || [ "$API/requirements.txt" -nt "$API/.venv/.deps-ok" ]; then
    blue "Installing backend packages..."
    "$API/.venv/bin/pip" install -q -r "$API/requirements.txt"
    touch "$API/.venv/.deps-ok"
  fi
  [ -f "$API/.env" ] || { cp "$API/.env.example" "$API/.env"; blue "Created backend/.env from .env.example (set ADMIN_EMAIL / ADMIN_PASSWORD there)."; }

  while lsof -nP -iTCP:"$PORT_API" -sTCP:LISTEN >/dev/null 2>&1; do
    blue "Port $PORT_API is in use, trying $((PORT_API + 1))..."
    PORT_API=$((PORT_API + 1))
  done

  frontend_deps
  blue "Starting backend on http://localhost:$PORT_API ..."
  (cd "$API" && exec .venv/bin/uvicorn app.main:app --port "$PORT_API" --reload) &
  API_PID=$!
  trap 'kill $API_PID 2>/dev/null || true' EXIT INT TERM

  for _ in $(seq 1 30); do health "http://127.0.0.1:$PORT_API" >/dev/null && break; sleep 1; done
  health "http://127.0.0.1:$PORT_API" >/dev/null || { red "Backend did not start (see the log above)."; exit 1; }
  green "Backend ready."

  blue "Starting frontend; open the Local: address printed below (Ctrl+C stops both) ..."
  cd "$APP"
  VITE_API_URL="http://localhost:$PORT_API" npm run dev
  exit 0
fi

# ------------------------------------------------------------------ colab mode
URL="${1:-}"
if [ -z "$URL" ] && [ -f "$ENV_FILE" ]; then
  URL="$(grep -E '^VITE_API_URL=' "$ENV_FILE" | tail -1 | cut -d= -f2- | tr -d '"' || true)"
  [ -n "$URL" ] && blue "Using saved API URL: $URL"
fi

while true; do
  if [ -z "$URL" ]; then
    read -r -p "Paste the Colab tunnel URL (https://....trycloudflare.com): " URL
  fi
  URL="${URL%/}"
  case "$URL" in
    http://*|https://*) ;;
    *) red "That does not look like a URL."; URL=""; continue ;;
  esac
  blue "Checking $URL/api/health ..."
  if OUT="$(health "$URL")"; then
    green "Connected: $OUT"
    break
  fi
  red "No response from $URL. Is the Colab notebook running (cell 3) and is the URL current?"
  URL=""
done

save_url "$URL"
green "Saved VITE_API_URL=$URL to clearsar-app/.env"

frontend_deps
blue "Starting frontend; open the Local: address printed below (Ctrl+C to stop) ..."
cd "$APP"
exec npm run dev
