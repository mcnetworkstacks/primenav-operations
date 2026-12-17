#!/usr/bin/env bash
# Daily database backup for the Docker Compose installation.
#
# Run on the host from the project directory, e.g. from cron:
#   15 2 * * * cd /opt/primenav-operations && ./docker/backup.sh >> backups/backup.log 2>&1
#
# Writes backups/primenav-YYYYMMDD-HHMMSS.dump (pg_dump custom format), checks that the
# file can be read back, and deletes dumps older than BACKUP_KEEP_DAYS (default 30).
# Copy the backups directory to a second location (NAS, offsite) as well: a backup
# on the same disk does not protect against a disk failure.
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-backups}"
KEEP_DAYS="${BACKUP_KEEP_DAYS:-30}"
DB_NAME="${POSTGRES_DB:-primenav}"
DB_USER="${POSTGRES_USER:-primenav}"

mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"
stamp="$(date -u +%Y%m%d-%H%M%S)"
target="$BACKUP_DIR/primenav-$stamp.dump"
tmp="$target.partial"

umask 077
docker compose exec -T db pg_dump -U "$DB_USER" -d "$DB_NAME" -Fc > "$tmp"

# A dump that pg_restore cannot list is not a backup.
docker compose exec -T db pg_restore --list < "$tmp" > /dev/null
mv "$tmp" "$target"
echo "$(date -u +%FT%TZ) backup ok: $target ($(du -h "$target" | cut -f1))"

find "$BACKUP_DIR" -name 'primenav-*.dump' -type f -mtime +"$KEEP_DAYS" -print -delete
