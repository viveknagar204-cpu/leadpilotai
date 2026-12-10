#!/usr/bin/env bash
# Runs API + web + a mock Google Places, then drives the whole product in a real browser.
set -e
cleanup() { pkill -f "next-server" 2>/dev/null || true; pkill -f "next start" 2>/dev/null || true; pkill -f "uvicorn app.main" 2>/dev/null || true; pkill -f "e2e/mock_places.py" 2>/dev/null || true; }
cleanup; sleep 1
cd "$(dirname "$0")/../backend"
rm -f /tmp/e2e.db
export DATABASE_URL=sqlite:////tmp/e2e.db APP_ENV=development GOOGLE_PLACES_URL=http://127.0.0.1:9099/places:searchText CELERY_EAGER=true
python3 -m alembic upgrade head >/dev/null
python3 ../e2e/mock_places.py & MOCK=$!
python3 -m uvicorn app.main:app --port 8000 >/tmp/api.log 2>&1 & API=$!
cd ../frontend
BACKEND_URL=http://localhost:8000 NEXT_TELEMETRY_DISABLED=1 npx next start -p 3000 >/tmp/web.log 2>&1 & WEB=$!
trap cleanup EXIT
for i in $(seq 1 60); do curl -sf localhost:8000/api/health >/dev/null && curl -sf localhost:3000/login >/dev/null && break; sleep 0.5; done
python3 ../e2e/full.py
