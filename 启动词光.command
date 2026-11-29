#!/bin/bash
# 一键启动「词光」
cd "$(dirname "$0")" || exit 1
PORT="${PORT:-8791}"
PY="${PYTHON:-python3}"

if curl -s -o /dev/null -m 1 "http://127.0.0.1:${PORT}/api/settings"; then
  open "http://127.0.0.1:${PORT}/"
  echo "已在运行：http://127.0.0.1:${PORT}/"
  exit 0
fi

echo "启动中：http://127.0.0.1:${PORT}/"
sleep 1
open "http://127.0.0.1:${PORT}/"
exec "$PY" scripts/server.py --port "$PORT"
