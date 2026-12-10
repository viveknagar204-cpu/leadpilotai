#!/usr/bin/env bash
# Logical backup of the LeadPilot database. Usage: scripts/backup.sh [output_dir]
# Optional off-site copy to S3-compatible storage if BACKUP_S3_URI is set (needs the aws CLI):
#   BACKUP_S3_URI=s3://my-bucket/leadpilot AWS_ENDPOINT_URL=https://s3.example.com scripts/backup.sh
set -euo pipefail
OUT="${1:-./backups}"; mkdir -p "$OUT"
FILE="$OUT/leadpilot-$(date -u +%Y%m%dT%H%M%SZ).sql.gz"
if [ -n "${DATABASE_URL_PG:-}" ]; then
  pg_dump --no-owner --no-privileges "$DATABASE_URL_PG" | gzip -9 > "$FILE"
else
  docker compose exec -T db pg_dump -U leadpilot --no-owner --no-privileges leadpilot | gzip -9 > "$FILE"
fi
gzip -t "$FILE" && echo "Backup written and verified: $FILE ($(du -h "$FILE" | cut -f1))"
if [ -n "${BACKUP_S3_URI:-}" ]; then aws s3 cp "$FILE" "$BACKUP_S3_URI/" ${AWS_ENDPOINT_URL:+--endpoint-url "$AWS_ENDPOINT_URL"}; fi
# Keep the 14 most recent local backups.
ls -1t "$OUT"/leadpilot-*.sql.gz | tail -n +15 | xargs -r rm --
