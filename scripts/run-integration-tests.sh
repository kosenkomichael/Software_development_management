#!/usr/bin/env bash
set -euo pipefail

export RUN_LOCAL_API_TESTS=1

poetry run uvicorn app.main:app \
  --host 127.0.0.1 --port 8000 > api.log 2>&1 &
api_pid=$!

cleanup() {
  kill "$api_pid" 2>/dev/null || true
  wait "$api_pid" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

npx --yes wait-on@8.0.3 --timeout 120000 \
  http-get://127.0.0.1:8000/health

for test_file in tests/integration/test_*.py; do
  poetry run python -m unittest discover \
    -s tests/integration \
    -p "$(basename "$test_file")" \
    -v
done
