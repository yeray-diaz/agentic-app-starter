#!/usr/bin/env bash
# Deploy / update agentic-app-starter on a provisioned DigitalOcean Droplet.
#
#   ./scripts/deploy-droplet.sh <droplet-ip-or-host> [ssh-user] [ssh-key-path]
#
# Prerequisites on the Droplet:
#   - provisioned with deploy/cloud-init.yaml (Docker + compose plugin, /opt/agentic-app-starter)
#   - /opt/agentic-app-starter/.env created from .env.example (kept server-side; never synced from here)
# The app + Caddy stack is built on the Droplet and started with docker compose.
set -euo pipefail

HOST="${1:?Usage: $0 <droplet-ip-or-host> [ssh-user] [ssh-key-path]}"
SSH_USER="${2:-root}"
SSH_KEY="${3:-${SSH_KEY:-}}"
REMOTE_DIR="${REMOTE_DIR:-/opt/agentic-app-starter}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

SSH_OPTS=(-o StrictHostKeyChecking=accept-new -o ConnectTimeout=10 -o ServerAliveInterval=15)
if [ -n "$SSH_KEY" ]; then
  SSH_OPTS+=(-i "$SSH_KEY")
fi
SSH=(ssh "${SSH_OPTS[@]}" "${SSH_USER}@${HOST}")

echo "▸ checking Droplet ${SSH_USER}@${HOST}"
"${SSH[@]}" "command -v docker >/dev/null || { echo 'Docker is not installed yet — wait for cloud-init to finish (cloud-init status --wait)'; exit 1; }; docker compose version >/dev/null || { echo 'docker compose plugin missing'; exit 1; }; mkdir -p '${REMOTE_DIR}'"

echo "▸ syncing source → ${REMOTE_DIR} (server .env and data stay untouched)"
rsync -az --delete \
  --filter='P .env' \
  --filter='P .backup-env' \
  --filter='P backend/secrets/' \
  --exclude='.git/' \
  --exclude='.github/' \
  --exclude='.env' \
  --exclude='.backup-env' \
  --exclude='**/node_modules/' \
  --exclude='**/__pycache__/' \
  --exclude='*.pyc' \
  --exclude='frontend/.output/' \
  --exclude='frontend/.nitro/' \
  --exclude='frontend/.tanstack/' \
  --exclude='backend/.venv/' \
  --exclude='backend/.pytest_cache/' \
  --exclude='backend/data/' \
  --exclude='backend/secrets/' \
  --exclude='agent-engine/' \
  --exclude='e2e/' \
  --exclude='evals/' \
  --exclude='docs/' \
  --exclude='skills/' \
  --exclude='.DS_Store' \
  --exclude='*.log' \
  -e "ssh ${SSH_OPTS[*]}" \
  "${ROOT}/" "${SSH_USER}@${HOST}:${REMOTE_DIR}/"

# First deploy: sync has placed .env.example on the server; create .env and ask for it to be filled in.
if ! "${SSH[@]}" "test -f '${REMOTE_DIR}/.env'"; then
  "${SSH[@]}" "cp '${REMOTE_DIR}/.env.example' '${REMOTE_DIR}/.env' && chmod 600 '${REMOTE_DIR}/.env'"
  echo
  echo "First deploy: created ${REMOTE_DIR}/.env from .env.example on the Droplet."
  echo "Edit it there (set STARTER_DOMAIN, STARTER_APP_URL=https://<domain>, STARTER_REQUIRE_AUTH=1, optional OAuth/agent/VAPID keys):"
  echo "  ssh ${SSH_USER}@${HOST} 'nano ${REMOTE_DIR}/.env'"
  echo "then re-run this script."
  exit 0
fi

echo "▸ building + starting the stack (first build can take a few minutes on 1 GB + swap)"
"${SSH[@]}" "cd '${REMOTE_DIR}' && docker compose up -d --build --remove-orphans"

echo "▸ waiting for backend + frontend containers to become healthy (Caddy starts after both)"
"${SSH[@]}" "cd '${REMOTE_DIR}' && for i in \$(seq 1 90); do
  if docker compose exec -T backend curl -fsS http://127.0.0.1:8000/api/ready >/dev/null 2>&1 \
     && docker compose exec -T frontend node -e \"fetch('http://127.0.0.1:3000/login').then((r) => process.exit(r.ok ? 0 : 1)).catch(() => process.exit(1))\" >/dev/null 2>&1; then
    echo 'backend + frontend healthy'; break
  fi
  sleep 2
done
# Caddy bind-mounts its Caddyfile: reload it so config edits apply without recreating the container.
docker compose exec -T caddy caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null 2>&1 || docker compose restart caddy >/dev/null
docker compose ps --format 'table {{.Service}}\t{{.Status}}'
docker compose exec -T backend curl -fsS http://127.0.0.1:8000/api/ready || { echo 'backend did not become healthy — recent logs:'; docker compose logs --tail=80 backend frontend; exit 1; }
echo
docker compose exec -T frontend node -e \"fetch('http://127.0.0.1:3000/login').then((r) => { if (!r.ok) process.exit(1); console.log('frontend /login HTTP ' + r.status) }).catch(() => process.exit(1))\" || { echo 'frontend did not become healthy — recent logs:'; docker compose logs --tail=80 frontend; exit 1; }
"

DOMAIN="$("${SSH[@]}" "grep -E '^STARTER_DOMAIN=' '${REMOTE_DIR}/.env' | head -1 | cut -d= -f2- | tr -d '\r'")"
echo
echo "✓ deployed to ${HOST}"
echo "  URL:    https://${DOMAIN:-<your domain>}  (health: https://${DOMAIN:-<domain>}/api/health)"
echo "  status: ssh ${SSH_USER}@${HOST} 'cd ${REMOTE_DIR} && docker compose ps'"
echo "  logs:   ssh ${SSH_USER}@${HOST} 'cd ${REMOTE_DIR} && docker compose logs -f --tail=100'"
echo "  update: re-run this script"
