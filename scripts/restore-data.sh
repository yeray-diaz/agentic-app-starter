#!/usr/bin/env bash
# Restore the JSON store volume from a backup archive created by scripts/backup-data.sh.
# Runs on the Droplet as root:
#
#   ./scripts/restore-data.sh /var/backups/agentic-app-starter/starter-data-20260101-031500.tar.gz.age
#
# Stops the backend, replaces the contents of `agentic-app-starter_starter_data`, starts the backend and
# waits for /api/ready. Encrypted `.age` archives are decrypted with /opt/agentic-app-starter/.backup-age-key
# (or BACKUP_AGE_IDENTITY from .backup-env). Take a fresh backup first if the current data matters.
set -euo pipefail
umask 077

ARCHIVE="${1:?Usage: $0 /var/backups/agentic-app-starter/starter-data-<stamp>.tar.gz[.age]}"
VOLUME="${BACKUP_VOLUME:-agentic-app-starter_starter_data}"
APP_DIR="${REMOTE_DIR:-/opt/agentic-app-starter}"
BACKUP_ENV="${BACKUP_ENV:-/opt/agentic-app-starter/.backup-env}"
HELPER_IMAGE="${BACKUP_HELPER_IMAGE:-alpine:3.20}"
if [ -f "$BACKUP_ENV" ]; then
  # shellcheck disable=SC1090
  . "$BACKUP_ENV"
fi

[ -f "$ARCHIVE" ] || { echo "archive not found: $ARCHIVE" >&2; exit 1; }
docker volume inspect "$VOLUME" >/dev/null 2>&1 || { echo "volume $VOLUME not found" >&2; exit 1; }
ARCHIVE_DIR="$(cd "$(dirname "$ARCHIVE")" && pwd)"
ARCHIVE_NAME="$(basename "$ARCHIVE")"
CLEANUP=""
trap '[ -n "${CLEANUP:-}" ] && rm -f "$CLEANUP"' EXIT
if [ "${ARCHIVE_NAME%.age}" != "$ARCHIVE_NAME" ]; then
  command -v age >/dev/null || { echo "age is required to decrypt $ARCHIVE_NAME" >&2; exit 1; }
  IDENTITY="${BACKUP_AGE_IDENTITY:-/opt/agentic-app-starter/.backup-age-key}"
  [ -f "$IDENTITY" ] || { echo "age identity not found: $IDENTITY" >&2; exit 1; }
  PLAIN_NAME=".restore-$(date -u +%Y%m%d%H%M%S)-$RANDOM.tar.gz"
  age -d -i "$IDENTITY" -o "${ARCHIVE_DIR}/${PLAIN_NAME}" "$ARCHIVE"
  ARCHIVE_NAME="$PLAIN_NAME"
  CLEANUP="${ARCHIVE_DIR}/${PLAIN_NAME}"
fi

echo "▸ stopping backend and restoring $ARCHIVE_NAME into $VOLUME"
cd "$APP_DIR"
docker compose stop backend >/dev/null
docker run --rm \
  -e ARCHIVE_NAME="$ARCHIVE_NAME" \
  -v "${VOLUME}:/data" \
  -v "${ARCHIVE_DIR}:/backup:ro" \
  "$HELPER_IMAGE" sh -c 'find /data -mindepth 1 -maxdepth 1 -exec rm -rf {} + && tar -xzf "/backup/$ARCHIVE_NAME" -C /data'
[ -n "$CLEANUP" ] && rm -f "$CLEANUP" && CLEANUP=""
docker compose start backend >/dev/null
docker compose up -d --no-build caddy >/dev/null 2>&1 || true

for _ in $(seq 1 30); do
  if docker compose exec -T backend curl -fsS http://127.0.0.1:8000/api/ready >/dev/null 2>&1; then
    echo "✓ restored and backend is ready"
    docker compose ps --format 'table {{.Service}}\t{{.Status}}'
    exit 0
  fi
  sleep 2
done
echo "restore finished but backend did not become ready — check: docker compose logs backend" >&2
exit 1
