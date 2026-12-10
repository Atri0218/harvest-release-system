#!/usr/bin/env sh
set -eu

DB_BACKUP="${1:?Usage: restore.sh <mysql.sql.gz> <app-data.tar.gz>}"
DATA_BACKUP="${2:?Usage: restore.sh <mysql.sql.gz> <app-data.tar.gz>}"
COMPOSE_ENV_FILE="${COMPOSE_ENV_FILE:-.env.production}"

echo "Stopping backend and frontend..."
docker compose --env-file "$COMPOSE_ENV_FILE" stop frontend backend

echo "Restoring MySQL..."
gunzip -c "$DB_BACKUP" | docker compose --env-file "$COMPOSE_ENV_FILE" exec -T mysql sh -c \
  'exec mysql -u root -p"$MYSQL_ROOT_PASSWORD" "$MYSQL_DATABASE"'

echo "Restoring uploads and Chroma..."
docker compose --env-file "$COMPOSE_ENV_FILE" run --rm --no-deps -T backend sh -c 'rm -rf /app/data && tar -xzf - -C /app' \
  < "$DATA_BACKUP"

docker compose --env-file "$COMPOSE_ENV_FILE" start backend frontend
echo "Restore completed."
