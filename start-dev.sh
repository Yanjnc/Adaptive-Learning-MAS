#!/usr/bin/env bash
# 一键启动后端（:8000）与前端（:5173）；Ctrl-C 一起停掉。
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
PYTHON="$ROOT/backend/.venv/Scripts/python.exe"
if [ ! -x "$PYTHON" ]; then
  PYTHON="$ROOT/backend/.venv/bin/python"
fi

cleanup() {
  kill "$BACKEND_PID" "$FRONTEND_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

(cd "$ROOT/backend" && exec "$PYTHON" -m uvicorn app.main:app --reload --port 8000) &
BACKEND_PID=$!
(cd "$ROOT/frontend" && exec ./node_modules/.bin/vite) &
FRONTEND_PID=$!

wait
