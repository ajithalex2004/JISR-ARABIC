#!/usr/bin/env bash
# Back up the database (every run) and the content volume: textbook scans, OCR text, uploads.
# Run nightly from cron as root, e.g. at 02:30 UAE time:
#   30 2 * * * /opt/jisr/scripts/selfhost/backup.sh >> /var/log/jisr-backup.log 2>&1
# Keeps BACKUP_KEEP_DAYS days of database backups and the 3 newest content archives in
# BACKUP_DIR, and copies them off the server when BACKUP_RSYNC_TARGET is set.
# Backups contain children's personal data: keep BACKUP_DIR and the copies private.
. "$(dirname "$0")/common.sh"
dir="${BACKUP_DIR:-/var/backups/jisr}"
keep_days="${BACKUP_KEEP_DAYS:-14}"
stamp="$(date +%Y%m%d-%H%M)"
umask 077
mkdir -p "$dir"

echo "$(date -Is) backing up the database"
"${DC[@]}" exec -T postgres pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc > "$dir/db-$stamp.dump.part"
mv "$dir/db-$stamp.dump.part" "$dir/db-$stamp.dump"

echo "$(date -Is) backing up the content volume"
"${DC[@]}" exec -T api tar czf - -C /app/content . > "$dir/content-$stamp.tgz.part"
mv "$dir/content-$stamp.tgz.part" "$dir/content-$stamp.tgz"

# Old backups: database by age, content by count (each archive is a few GB).
find "$dir" -maxdepth 1 -name 'db-*.dump' -mtime +"$keep_days" -delete
ls -1t "$dir"/content-*.tgz 2>/dev/null | tail -n +4 | while read -r old; do rm -f -- "$old"; done
find "$dir" -maxdepth 1 -name '*.part' -mmin +600 -delete

if [ -n "${BACKUP_RSYNC_TARGET:-}" ]; then
    echo "$(date -Is) copying to $BACKUP_RSYNC_TARGET"
    rsync -a --delete "$dir/" "$BACKUP_RSYNC_TARGET/"
fi
echo "$(date -Is) done: $(du -sh "$dir/db-$stamp.dump" | cut -f1) database, $(du -sh "$dir/content-$stamp.tgz" | cut -f1) content"
