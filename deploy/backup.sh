#!/usr/bin/env bash
# Backs up the database and the uploaded files into ./backups (or $BACKUP_DIR), and keeps the newest $KEEP of each.
#   ./deploy/backup.sh
# Run it daily from cron, and copy ./backups OFF this server (a backup on the same disk dies with the disk).
set -euo pipefail
cd "$(dirname "$0")/.."

ENV_FILE=${ENV_FILE:-.env.prod}
COMPOSE=${COMPOSE:-docker compose --env-file $ENV_FILE -f compose.prod.yml}
BACKUP_DIR=${BACKUP_DIR:-backups}
KEEP=${KEEP:-14}

envval() { grep -E "^$1=" "$ENV_FILE" | tail -n1 | cut -d= -f2-; }
PG_USER=${POSTGRES_USER:-$(envval POSTGRES_USER)}
PG_DB=${POSTGRES_DB:-$(envval POSTGRES_DB)}
[ -n "$PG_USER" ] && [ -n "$PG_DB" ] || { echo "POSTGRES_USER / POSTGRES_DB not found in $ENV_FILE" >&2; exit 1; }

# The two commands can be replaced (used by the tests, or for a database that is not in Docker).
DUMP_CMD=${DUMP_CMD:-$COMPOSE exec -T db pg_dump -U $PG_USER -Fc $PG_DB}
MEDIA_CMD=${MEDIA_CMD:-$COMPOSE exec -T backend tar -C /app/media -czf - .}

stamp=$(date -u +%Y%m%dT%H%M%SZ)
mkdir -p "$BACKUP_DIR"
umask 077

db_tmp="$BACKUP_DIR/.db-$stamp.tmp"
media_tmp="$BACKUP_DIR/.media-$stamp.tmp"
trap 'rm -f "$db_tmp" "$media_tmp"' EXIT

$DUMP_CMD > "$db_tmp"
[ -s "$db_tmp" ] || { echo "Database dump is empty, nothing saved." >&2; exit 1; }
mv "$db_tmp" "$BACKUP_DIR/db-$stamp.dump"

$MEDIA_CMD > "$media_tmp"
[ -s "$media_tmp" ] || { echo "Uploads archive is empty, nothing saved for uploads." >&2; exit 1; }
mv "$media_tmp" "$BACKUP_DIR/media-$stamp.tar.gz"

# Keep only the newest $KEEP of each kind.
ls -1t "$BACKUP_DIR"/db-*.dump 2>/dev/null | tail -n +$((KEEP + 1)) | xargs -r rm -f
ls -1t "$BACKUP_DIR"/media-*.tar.gz 2>/dev/null | tail -n +$((KEEP + 1)) | xargs -r rm -f

echo "Saved $BACKUP_DIR/db-$stamp.dump and $BACKUP_DIR/media-$stamp.tar.gz"
