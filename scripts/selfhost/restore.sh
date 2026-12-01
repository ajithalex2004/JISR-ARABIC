#!/usr/bin/env bash
# Restore a backup made by backup.sh (or a database dump taken from Railway with pg_dump -Fc).
#   ./scripts/selfhost/restore.sh /var/backups/jisr/db-YYYYMMDD-HHMM.dump [/var/backups/jisr/content-YYYYMMDD-HHMM.tgz]
# This REPLACES the current database (and the content, if an archive is given).
. "$(dirname "$0")/common.sh"
dump="${1:?Usage: restore.sh db.dump [content.tgz]}"
content="${2:-}"
[ -s "$dump" ] || { echo "Database dump $dump is missing or empty." >&2; exit 1; }
[ -z "$content" ] || [ -s "$content" ] || { echo "Content archive $content is missing or empty." >&2; exit 1; }

read -r -p "This replaces the live database${content:+ and content}. Type RESTORE to continue: " answer
[ "$answer" = "RESTORE" ] || { echo "Cancelled."; exit 1; }

echo "Stopping the app (the database keeps running)..."
"${DC[@]}" stop web worker api
"${DC[@]}" up -d postgres

echo "Restoring the database..."
"${DC[@]}" exec -T postgres pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner --no-acl < "$dump" \
    || echo "pg_restore reported warnings (usually harmless 'does not exist' notices); check the app after it starts."

if [ -n "$content" ]; then
    echo "Restoring the content volume..."
    "${DC[@]}" run --rm -T --no-deps --entrypoint sh api -c 'find /app/content -mindepth 1 -delete && tar xzf - -C /app/content' < "$content"
fi

echo "Starting the app (it applies any missing database changes on start)..."
"${DC[@]}" up -d
echo "Restore finished."
