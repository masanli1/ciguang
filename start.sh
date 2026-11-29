#!/bin/bash
cd "$(dirname "$0")" || exit 1
exec "${PYTHON:-python3}" scripts/server.py --port "${PORT:-8791}"
