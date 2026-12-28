#!/usr/bin/env bash
# Back up agentic-app-starter data on the Droplet (nightly via /etc/cron.d/starter-backup).
#   - MONGODB_URI set in /opt/agentic-app-starter/.env → `mongodump` via a throwaway mongo:7 container into
#     /var/backups/agentic-app-starter/starter-mongo-<stamp>.archive.gz (0600). Use this for MongoDB Atlas.
#   - Otherwise → archive the `agentic-app-starter_starter_data` JSON Docker volume into
#     /var/backups/agentic-app-starter/starter-data-<stamp>.tar.gz (0600).
#   - Keeps the newest BACKUP_KEEP (default 14) archives of each kind.
#   - Encryption at rest: if BACKUP_AGE_RECIPIENT is set in /opt/agentic-app-starter/.backup-env, the archive
#     is encrypted with age (X25519 public key) to <archive>.age and the plaintext is removed.
#     The private identity stays on the Droplet at /opt/agentic-app-starter/.backup-age-key (0600); back it
#     up separately (e.g. password manager) + Droplet backups are recommended.
#   - Optional offsite copy: if rclone is installed and BACKUP_RCLONE_REMOTE is set (e.g.
#     "remote:starter-backups"), the (encrypted) archive is copied there. Put that variable in
#     /opt/agentic-app-starter/.backup-env (chmod 600, never synced from git).
set -euo pipefail
umask 077

APP_DIR="${REMOTE_DIR:-/opt/agentic-app-starter}"
ENV_FILE="${ENV_FILE:-$APP_DIR/.env}"
BACKUP_ENV="${BACKUP_ENV:-$APP_DIR/.backup-env}"
OUT_DIR="${BACKUP_DIR:-/var/backups/agentic-app-starter}"
KEEP="${BACKUP_KEEP:-14}"
VOLUME="${BACKUP_VOLUME:-agentic-app-starter_starter_data}"
HELPER_IMAGE="${BACKUP_HELPER_IMAGE:-alpine:3.20}"
MONGO_IMAGE="${MONGO_HELPER_IMAGE:-mongo:7}"

if [ -f "$BACKUP_ENV" ]; then
  # shellcheck disable=SC1090
  . "$BACKUP_ENV"
fi

_env_val() {
  [ -f "$ENV_FILE" ] || return 0
  grep -E "^[[:space:]]*$1=" "$ENV_FILE" | tail -1 | cut -d= -f2- \
    | sed -e 's/^"//' -e 's/"$//' -e "s/^'//" -e "s/'$//" | tr -d '\r'
}

rotate() {
  ls -1t "$1" 2>/dev/null | tail -n +"$((KEEP + 1))" | xargs -r rm -f
}

encrypt_archive() {
  local archive="$1"
  if [ -z "${BACKUP_AGE_RECIPIENT:-}" ]; then
    printf '%s' "$archive"
    return 0
  fi
  command -v age >/dev/null || { echo "BACKUP_AGE_RECIPIENT is set but age is not installed" >&2; return 1; }
  if ! age -r "$BACKUP_AGE_RECIPIENT" -o "${archive}.age" "$archive"; then
    rm -f "${archive}.age"
    echo "age encryption failed" >&2
    return 1
  fi
  rm -f "$archive"
  chmod 600 "${archive}.age"
  printf '%s' "${archive}.age"
}

copy_offsite() {
  local archive="$1"
  if [ -n "${BACKUP_RCLONE_REMOTE:-}" ] && command -v rclone >/dev/null 2>&1; then
    rclone copy "$archive" "$BACKUP_RCLONE_REMOTE" --no-traverse >/dev/null
    echo " + copied to $BACKUP_RCLONE_REMOTE"
  fi
}

command -v docker >/dev/null || { echo "docker not found" >&2; exit 1; }
mkdir -p "$OUT_DIR"
OUT_DIR="$(cd "$OUT_DIR" && pwd)"
chmod 700 "$OUT_DIR"
STAMP="$(date -u +%Y%m%d-%H%M%S)"

MONGODB_URI="$(_env_val MONGODB_URI)"
MONGODB_DB="$(_env_val MONGODB_DB)"
[ -n "$MONGODB_DB" ] || MONGODB_DB="starter"

if [ -n "$MONGODB_URI" ]; then
  # Atlas / MongoDB path: full logical dump of our database (users, sessions, content, events…).
  OUT="$OUT_DIR/starter-mongo-$STAMP.archive.gz"
  if ! docker run --rm \
    -v "${OUT_DIR}:/backup" \
    -e MONGODB_URI="$MONGODB_URI" \
    -e MONGODB_DB="$MONGODB_DB" \
    -e STAMP="$STAMP" \
    "$MONGO_IMAGE" sh -c 'mongodump --uri="$MONGODB_URI" --db="$MONGODB_DB" --archive="/backup/starter-mongo-${STAMP}.archive.gz" --gzip --quiet'; then
    rm -f "$OUT"
    echo "mongodump failed" >&2
    exit 1
  fi
  chmod 600 "$OUT"
  OUT="$(encrypt_archive "$OUT")"
  rotate "$OUT_DIR"/starter-mongo-*
  echo "$(date -u +%FT%TZ) mongo backup ok: $OUT ($(du -h "$OUT" | cut -f1), keeping newest $KEEP)"
  copy_offsite "$OUT"
  exit 0
fi

# JSON-store path: tar the Docker volume.
docker volume inspect "$VOLUME" >/dev/null 2>&1 || {
  echo "volume $VOLUME not found — has the stack been started at least once?" >&2
  exit 1
}
OUT="$OUT_DIR/starter-data-$STAMP.tar.gz"
docker run --rm -v "${VOLUME}:/data:ro" -v "${OUT_DIR}:/backup" "$HELPER_IMAGE" \
  tar -czf "/backup/starter-data-${STAMP}.tar.gz" -C /data .
chmod 600 "$OUT"
OUT="$(encrypt_archive "$OUT")"
rotate "$OUT_DIR"/starter-data-*
echo "$(date -u +%FT%TZ) backup ok: $OUT ($(du -h "$OUT" | cut -f1), keeping newest $KEEP)"
copy_offsite "$OUT"
