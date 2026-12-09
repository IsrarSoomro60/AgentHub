#!/usr/bin/env bash
# Restores a backup. THIS REPLACES the current database (and, if given, the uploaded files).
#   ./deploy/restore.sh backups/db-20261026T120000Z.dump [backups/media-20261026T120000Z.tar.gz] --yes
set -euo pipefail
cd "$(dirname "$0")/.."

ENV_FILE=${ENV_FILE:-.env.prod}
COMPOSE=${COMPOSE:-docker compose --env-file $ENV_FILE -f compose.prod.yml}
envval() { grep -E "^$1=" "$ENV_FILE" | tail -n1 | cut -d= -f2-; }

confirmed=0; files=()
for arg in "$@"; do
  if [ "$arg" = "--yes" ]; then confirmed=1; else files+=("$arg"); fi
done
DB_FILE=${files[0]:-}; MEDIA_FILE=${files[1]:-}
[ -n "$DB_FILE" ] && [ -f "$DB_FILE" ] || { echo "Usage: $0 <db-....dump> [media-....tar.gz] --yes" >&2; exit 1; }
[ -z "$MEDIA_FILE" ] || [ -f "$MEDIA_FILE" ] || { echo "Uploads archive not found: $MEDIA_FILE" >&2; exit 1; }
[ "$confirmed" = 1 ] || { echo "This replaces the current data with $DB_FILE. Run again with --yes to go ahead." >&2; exit 1; }

PG_USER=${POSTGRES_USER:-$(envval POSTGRES_USER)}
PG_DB=${POSTGRES_DB:-$(envval POSTGRES_DB)}
RESTORE_CMD=${RESTORE_CMD:-$COMPOSE exec -T db pg_restore -U $PG_USER -d $PG_DB --clean --if-exists --no-owner}
RESTORE_MEDIA_CMD=${RESTORE_MEDIA_CMD:-$COMPOSE exec -T backend tar -C /app/media -xzf -}
STOP_CMD=${STOP_CMD:-$COMPOSE stop backend worker beat nginx}
START_CMD=${START_CMD:-$COMPOSE up -d}

$STOP_CMD
$RESTORE_CMD < "$DB_FILE"
if [ -n "$MEDIA_FILE" ]; then $RESTORE_MEDIA_CMD < "$MEDIA_FILE"; fi
$START_CMD
echo "Restored $DB_FILE${MEDIA_FILE:+ and $MEDIA_FILE}. The app runs migrations on start, so an older backup is brought up to date."
