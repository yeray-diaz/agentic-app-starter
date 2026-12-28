#!/usr/bin/env bash
# Everything in one command: secret scan, backend tests, evals + agent offline tests, frontend
# tests, typecheck+build, prerender assertions and (if the servers are up) the Playwright smoke suite.
# Usage: ./scripts/check.sh
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
PY="${PYTHON:-$ROOT/backend/.venv/bin/python}"
if [ ! -x "$PY" ]; then
  PY="$(command -v python3)"
fi

echo "▸ secret scan"
./scripts/verify-no-secrets.sh

if [ -d scripts/tests ]; then
  echo "▸ scaffold + template tests"
  "$PY" -m pytest -q scripts/tests
fi

echo "▸ backend tests"
(cd backend && "$PY" -m pytest -q)

# scaffold:agent:start
echo "▸ eval harness + agent offline tests"
"$PY" -m pytest -q evals/test_runner.py agent-engine/tests
# scaffold:agent:end

echo "▸ frontend unit tests"
(cd frontend && npm test --silent)

echo "▸ frontend build + typecheck"
(cd frontend && npm run build --silent 2>&1 | grep -E "error|✓ built" | tail -3)

echo "▸ prerendered public pages"
grep -q "Ship your next agentic app on solid plumbing" frontend/.output/public/index.html
grep -q "Privacy Policy" frontend/.output/public/privacy/index.html
grep -q "Terms of Service" frontend/.output/public/terms/index.html
# `/login` depends on ?mode=register / ?oauth_error — it must stay dynamic (not prerendered).
[ ! -e frontend/.output/public/login/index.html ]
echo "  ✓ /, /privacy, /terms prerendered; /login stays SSR"

E2E_API_URL="${STARTER_E2E_API_URL:-http://127.0.0.1:8000}"
E2E_WEB_URL="${STARTER_E2E_WEB_URL:-http://localhost:5173}"
# Only run e2e against a starter backend + frontend (avoid hitting some other app on the same ports).
HEALTH_JSON="$(curl -sf -m 2 "$E2E_API_URL/api/health" 2>/dev/null || true)"
LANDING_HTML="$(curl -sf -m 2 "$E2E_WEB_URL/" 2>/dev/null || true)"
if printf '%s' "$HEALTH_JSON" | grep -q '"service":"agentic-app-starter"' && printf '%s' "$LANDING_HTML" | grep -q "Ship your next agentic app on solid plumbing"; then
  echo "▸ e2e smoke (Playwright) — $E2E_WEB_URL → $E2E_API_URL"
  STARTER_URL="$E2E_WEB_URL" STARTER_API_URL="$E2E_API_URL" node e2e/smoke.mjs
else
  echo "▸ e2e smoke — skipped (no starter backend/frontend on $E2E_API_URL / $E2E_WEB_URL; start them or set STARTER_E2E_API_URL / STARTER_E2E_WEB_URL)"
fi
echo "✓ all checks passed"
