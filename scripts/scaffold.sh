#!/usr/bin/env bash
# Create a new, renamed app from this starter in a new directory.
#
#   ./scripts/scaffold.sh --name "Acme Tracker" --slug acme-tracker --dest ../acme-tracker \
#       [--prefix ACME_] [--package acme_tracker] [--domain app.acme.example]
#       [--remove calendar,push,agent,admin,analytics,oauth]
#       [--git-init --git-name "Your Name" --git-email "you@users.noreply.github.com"]
#
# The destination must be new or empty. The starter repo itself is never modified.
# See scripts/scaffold.py (and SKILL.md) for the full checklist and what gets renamed/removed.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="${PYTHON:-python3}"
exec "$PY" "$ROOT/scripts/scaffold.py" "$@"
