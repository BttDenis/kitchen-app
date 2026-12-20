#!/bin/bash
# Ежедневный бэкап SQLite: sqlite3 .backup → /home/kitchen/backups, храним 14 последних.
# Сначала ждёт, пока не закончится скан картинга.
set -euo pipefail

DB=${KITCHEN_DB:-/home/kitchen/data/kitchen.db}
DIR=${BACKUP_DIR:-/home/kitchen/backups}
KEEP=${BACKUP_KEEP:-14}

/home/kitchen/app/deploy/wait-karting.sh 1800

mkdir -p "$DIR"
if [ ! -f "$DB" ]; then
    echo "no database at $DB, nothing to back up"
    exit 0
fi

out="$DIR/kitchen-$(date +%Y%m%d-%H%M%S).db"
nice -n 10 sqlite3 "$DB" ".backup '$out'"
nice -n 10 gzip -f "$out"
echo "backup written: $out.gz"

# Оставить только $KEEP последних
ls -1t "$DIR"/kitchen-*.db.gz 2>/dev/null | tail -n +$((KEEP + 1)) | xargs -r rm -f --
