#!/usr/bin/env sh
set -eu

OUTPUT_DIR="${1:-./backups}"
STAMP="$(date +%Y%m%d-%H%M%S)"
COMPOSE_ENV_FILE="${COMPOSE_ENV_FILE:-.env.production}"
mkdir -p "$OUTPUT_DIR"

docker compose --env-file "$COMPOSE_ENV_FILE" exec -T mysql sh -c \
  'exec mysqldump --single-transaction --routines --events --set-gtid-purged=OFF -u root -p"$MYSQL_ROOT_PASSWORD" "$MYSQL_DATABASE"' \
  | gzip > "$OUTPUT_DIR/mysql-$STAMP.sql.gz"

docker compose --env-file "$COMPOSE_ENV_FILE" exec -T backend tar -czf - -C /app data \
  > "$OUTPUT_DIR/app-data-$STAMP.tar.gz"

echo "Backup completed: $OUTPUT_DIR/mysql-$STAMP.sql.gz and app-data-$STAMP.tar.gz"
