#!/bin/bash
# Full database backup into ./backups (keeps the last 30). Run by hand or daily by launchd.
source "$(dirname "$0")/_env.sh"
cd "$ROOT/backend"
BACKUP_DIR="${BACKUP_DIR:-$ROOT/backups}"; mkdir -p "$BACKUP_DIR"
FILE="$BACKUP_DIR/textile_erp-$(date +%Y-%m-%d_%H%M).sql.gz"
PGBIN=$(.venv/bin/python -c "import pgserver,os;print(os.path.join(os.path.dirname(pgserver.__file__),'pginstall','bin'))")
"$PGBIN/pg_dump" -h "$PGDATA_DIR" -U textile textile_erp | gzip > "$FILE" \
  && [ -s "$FILE" ] && echo "backup saved: $FILE" || { echo "BACKUP FAILED"; rm -f "$FILE"; exit 1; }
ls -1t "$BACKUP_DIR"/textile_erp-*.sql.gz | tail -n +31 | while read -r old; do rm -f "$old"; done
