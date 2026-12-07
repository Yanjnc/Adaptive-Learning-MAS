#!/usr/bin/env bash
# 一键启动后端（:8000）与前端（:5173）；Ctrl-C 一起停掉。首次运行会装好依赖。
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
PYTHON="$ROOT/backend/.venv/Scripts/python.exe"
if [ ! -x "$PYTHON" ]; then
  PYTHON="$ROOT/backend/.venv/bin/python"
fi
if [ ! -x "$PYTHON" ]; then
  echo "后端虚拟环境缺失，正在创建并安装依赖…" >&2
  (cd "$ROOT/backend" && python -m venv .venv)
  PYTHON="$ROOT/backend/.venv/Scripts/python.exe"
  [ -x "$PYTHON" ] || PYTHON="$ROOT/backend/.venv/bin/python"
  (cd "$ROOT/backend" && "$PYTHON" -m pip install -e '.[dev]')
fi
if [ ! -x "$ROOT/frontend/node_modules/.bin/vite" ]; then
  echo "前端依赖缺失，正在安装…" >&2
  (cd "$ROOT/frontend" && npm ci)
fi

cleanup() {
  kill "$BACKEND_PID" "$FRONTEND_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

(cd "$ROOT/backend" && exec "$PYTHON" -m uvicorn app.main:app --reload --port 8000) &
BACKEND_PID=$!
(cd "$ROOT/frontend" && exec ./node_modules/.bin/vite) &
FRONTEND_PID=$!

# 任一进程退出就一起收摊，别让脚本假装成功。
wait -n "$BACKEND_PID" "$FRONTEND_PID"
