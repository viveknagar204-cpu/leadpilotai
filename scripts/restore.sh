#!/usr/bin/env bash
# Restore a backup into an EMPTY database. Usage: scripts/restore.sh backup.sql.gz
# Rehearse this on a scratch database regularly; an untested backup is not a backup.
set -euo pipefail
FILE="${1:?usage: restore.sh backup.sql.gz}"
if [ -n "${DATABASE_URL_PG:-}" ]; then gunzip -c "$FILE" | psql -v ON_ERROR_STOP=1 "$DATABASE_URL_PG"
else gunzip -c "$FILE" | docker compose exec -T db psql -v ON_ERROR_STOP=1 -U leadpilot leadpilot; fi
echo "Restore complete. Run: alembic current   (should show the latest revision)"
