#!/bin/sh
# Daily PostgreSQL backup. Keeps the last BACKUP_KEEP_DAYS days (default 30).
# Runs inside the compose "backup" service; also usable on a host with pg_dump
# by exporting POSTGRES_* variables and BACKUP_DIR.
set -eu
BACKUP_DIR="${BACKUP_DIR:-/backups}"
KEEP_DAYS="${BACKUP_KEEP_DAYS:-30}"
STAMP="$(date +%Y%m%d_%H%M%S)"
mkdir -p "$BACKUP_DIR"
OUT="$BACKUP_DIR/${POSTGRES_DB}_${STAMP}.sql.gz"
PGPASSWORD="$POSTGRES_PASSWORD" pg_dump -h "${POSTGRES_HOST:-db}" -p "${POSTGRES_PORT:-5432}" \
  -U "$POSTGRES_USER" "$POSTGRES_DB" | gzip > "$OUT.tmp"
mv "$OUT.tmp" "$OUT"
# prune old dumps
find "$BACKUP_DIR" -name "${POSTGRES_DB}_*.sql.gz" -type f -mtime +"$KEEP_DAYS" -exec rm -f {} +
echo "[$(date)] backup written: $OUT"
