#!/usr/bin/env bash
# Runs ON the Droplet (called by the GitHub deploy job; safe to run manually over SSH).
# Pulls the exact backend/frontend/caddy image tags supplied in the environment, restarts the
# stack, reloads Caddy (its Caddyfile is a bind mount), waits for both healthchecks and pins the
# deployed tags in /opt/agentic-app-starter/.env so later manual `docker compose up -d` restarts reuse them.
#
#   BACKEND_IMAGE=ghcr.io/<owner>/agentic-app-starter-backend:<sha> \
#   FRONTEND_IMAGE=ghcr.io/<owner>/agentic-app-starter-frontend:<sha> \
#   CADDY_IMAGE=ghcr.io/<owner>/agentic-app-starter-caddy:<sha> \
#   bash scripts/remote-up.sh
#
# Requires: docker login ghcr.io (skipped when SKIP_PULL=1 for local image tests).
set -euo pipefail

REMOTE_DIR="${REMOTE_DIR:-/opt/agentic-app-starter}"
cd "$REMOTE_DIR"

pin_image_env() {
  local env_file="$REMOTE_DIR/.env" key val
  [ -f "$env_file" ] || return 0
  for key in BACKEND_IMAGE FRONTEND_IMAGE CADDY_IMAGE; do
    val="${!key:-}"
    [ -n "$val" ] || continue
    if grep -q "^${key}=" "$env_file"; then
      sed -i "s|^${key}=.*|${key}=${val}|" "$env_file"
    else
      printf '%s=%s\n' "$key" "$val" >> "$env_file"
    fi
  done
}
: "${BACKEND_IMAGE:?BACKEND_IMAGE is required (e.g. ghcr.io/owner/agentic-app-starter-backend:<sha>)}"
: "${FRONTEND_IMAGE:?FRONTEND_IMAGE is required (e.g. ghcr.io/owner/agentic-app-starter-frontend:<sha>)}"
export BACKEND_IMAGE FRONTEND_IMAGE
export CADDY_IMAGE="${CADDY_IMAGE:-}"

if [ "${SKIP_PULL:-0}" != "1" ]; then
  docker compose pull
fi

# --no-build: deploy the exact images just pulled, never a stale local build.
docker compose up -d --remove-orphans --no-build

# Caddy bind-mounts its Caddyfile, so compose does not detect content changes: reload it explicitly.
docker compose exec -T caddy caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null 2>&1 \
  || docker compose restart caddy >/dev/null

for _ in $(seq 1 45); do
  if docker compose exec -T backend curl -fsS http://127.0.0.1:8000/api/ready >/dev/null 2>&1 \
    && docker compose exec -T frontend node -e "fetch('http://127.0.0.1:3000/login').then((r) => process.exit(r.ok ? 0 : 1)).catch(() => process.exit(1))" >/dev/null 2>&1; then
    pin_image_env
    docker compose ps --format 'table {{.Service}}\t{{.Image}}\t{{.Status}}'
    exit 0
  fi
  sleep 2
done

echo "services did not become healthy — recent logs:" >&2
docker compose ps >&2 || true
docker compose logs --tail=80 backend frontend caddy >&2 || true
exit 1
