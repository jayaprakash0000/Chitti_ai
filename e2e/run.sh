#!/usr/bin/env bash
# Starts a fake provider, the real backend and the built frontend, then drives them in Chromium.
set -euo pipefail
cd "$(dirname "$0")/.."
work=$(mktemp -d)
trap 'kill $(jobs -p) 2>/dev/null || true; rm -rf "$work"' EXIT
(cd e2e && exec python -m uvicorn fake_provider:app --port 8999 --log-level warning) &
(cd backend && DATABASE_URL="${E2E_DATABASE_URL:-sqlite+aiosqlite:///$work/e2e.db}" UPLOAD_DIR="$work/up" \
  OPENAI_API_KEY=test OPENAI_BASE_URL=http://127.0.0.1:8999/v1 OPENAI_MODEL=test-model \
  exec python -m uvicorn app.main:app --port 8000 --log-level warning) &
(cd frontend && exec node node_modules/next/dist/bin/next start -p 3000 >"$work/web.log" 2>&1) &
for port in 8999 8000 3000; do for _ in $(seq 60); do (echo >/dev/tcp/127.0.0.1/$port) 2>/dev/null && break; sleep 0.5; done; done
node e2e/flow.js
