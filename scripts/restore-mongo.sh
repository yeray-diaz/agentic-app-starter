#!/usr/bin/env bash
# Restore a MongoDB/Atlas dump created by scripts/backup-data.sh.
# Runs on the Droplet as root:
#
#   ./scripts/restore-mongo.sh /var/backups/agentic-app-starter/starter-mongo-20260101-031500.archive.gz.age
#   ./scripts/restore-mongo.sh /var/backups/agentic-app-starter/starter-mongo-20260101-031500.archive.gz
#
# Reads MONGODB_URI / MONGODB_DB from /opt/agentic-app-starter/.env. Encrypted `.age` archives are decrypted
# with /opt/agentic-app-starter/.backup-age-key (or BACKUP_AGE_IDENTITY from .backup-env). Uses --drop, so
# collections present in the archive are replaced by the backup; collections created after the
# backup are left alone.
set -euo pipefail
umask 077

ARCHIVE="${1:?Usage: $0 /var/backups/agentic-app-starter/starter-mongo-<stamp>.archive.gz[.age]}"
ENV_FILE="${ENV_FILE:-/opt/agentic-app-starter/.env}"
BACKUP_ENV="${BACKUP_ENV:-/opt/agentic-app-starter/.backup-env}"
MONGO_IMAGE="${MONGO_HELPER_IMAGE:-mongo:7}"
if [ -f "$BACKUP_ENV" ]; then
  # shellcheck disable=SC1090
  . "$BACKUP_ENV"
fi

[ -f "$ARCHIVE" ] || { echo "archive not found: $ARCHIVE" >&2; exit 1; }
[ -f "$ENV_FILE" ] || { echo "env file not found: $ENV_FILE" >&2; exit 1; }

_env_val() {
  grep -E "^[[:space:]]*$1=" "$ENV_FILE" | tail -1 | cut -d= -f2- \
    | sed -e 's/^"//' -e 's/"$//' -e "s/^'//" -e "s/'$//" | tr -d '\r'
}
MONGODB_URI="$(_env_val MONGODB_URI)"
MONGODB_DB="$(_env_val MONGODB_DB)"
[ -n "$MONGODB_DB" ] || MONGODB_DB="starter"
[ -n "$MONGODB_URI" ] || { echo "MONGODB_URI is not set in $ENV_FILE" >&2; exit 1; }

ARCHIVE_DIR="$(cd "$(dirname "$ARCHIVE")" && pwd)"
ARCHIVE_NAME="$(basename "$ARCHIVE")"
CLEANUP=""
trap '[ -n "${CLEANUP:-}" ] && rm -f "$CLEANUP"' EXIT
if [ "${ARCHIVE_NAME%.age}" != "$ARCHIVE_NAME" ]; then
  command -v age >/dev/null || { echo "age is required to decrypt $ARCHIVE_NAME" >&2; exit 1; }
  IDENTITY="${BACKUP_AGE_IDENTITY:-/opt/agentic-app-starter/.backup-age-key}"
  [ -f "$IDENTITY" ] || { echo "age identity not found: $IDENTITY" >&2; exit 1; }
  PLAIN_NAME=".restore-$(date -u +%Y%m%d%H%M%S)-$RANDOM.archive.gz"
  age -d -i "$IDENTITY" -o "${ARCHIVE_DIR}/${PLAIN_NAME}" "$ARCHIVE"
  ARCHIVE_NAME="$PLAIN_NAME"
  CLEANUP="${ARCHIVE_DIR}/${PLAIN_NAME}"
fi

echo "▸ restoring $ARCHIVE_NAME into MongoDB database $MONGODB_DB"
docker run --rm \
  -v "${ARCHIVE_DIR}:/backup:ro" \
  -e MONGODB_URI="$MONGODB_URI" \
  -e MONGODB_DB="$MONGODB_DB" \
  -e ARCHIVE_NAME="$ARCHIVE_NAME" \
  "$MONGO_IMAGE" sh -c 'mongorestore --uri="$MONGODB_URI" --nsInclude="$MONGODB_DB.*" --archive="/backup/$ARCHIVE_NAME" --gzip --drop --quiet'
echo "✓ restore complete — check: ssh root@<droplet> 'cd /opt/agentic-app-starter && docker compose exec -T backend curl -fsS http://127.0.0.1:8000/api/ready'"
