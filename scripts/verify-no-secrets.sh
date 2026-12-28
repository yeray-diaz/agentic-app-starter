#!/usr/bin/env bash
# Scan repository text files for secrets and source-app identifiers.
# Usage: ./scripts/verify-no-secrets.sh
set -euo pipefail
cd "$(dirname "$0")/.."
PY="${PYTHON:-backend/.venv/bin/python}"
if [ ! -x "$PY" ]; then
  PY="$(command -v python3)"
fi
exec "$PY" scripts/verify-no-secrets.py
