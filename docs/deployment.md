# Deployment guide

## Requirements
Docker 24+ with Compose v2, a domain name, TLS certificates, an SMTP account (to send email), and optionally Google Places,
WhatsApp Business Cloud API, an LLM provider and Sentry.

## 1. Configure
```bash
cp .env.example .env
python3 -c "import secrets; print(secrets.token_urlsafe(48))"      # -> SECRET_KEY
# set POSTGRES_PASSWORD, REDIS_PASSWORD, DOMAIN, optionally SENTRY_DSN
```
`SECRET_KEY` also derives the key that encrypts stored integration credentials. **Changing it makes saved credentials
unreadable** (they are treated as not configured and must be re-entered), and invalidates sessions. Back it up securely.

## 2. TLS
Place `fullchain.pem` and `privkey.pem` in `./certs` (e.g. via Let's Encrypt/certbot) and replace `example.com` in
`infra/nginx/leadpilot.conf`.

## 3. Start
```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
docker compose exec api alembic current        # should print 0004 (head)
```
Production overlay: database and API are not published to the host, Redis is password-protected, the API runs with
`APP_ENV=production` (the app refuses to start with a weak secret or insecure cookies), a Celery worker + beat runs
discovery jobs, scheduled outreach, freshness and retention sweeps, and nginx terminates TLS with edge rate limits.
Optional n8n: `docker compose --profile n8n ... up -d`.

## 4. First login
Registration is open by default so you can create the owner account. Then set `ALLOW_OPEN_REGISTRATION=false` and
recreate the `api` service; add teammates under **Team**.

## 5. Connect providers (Integrations page, owner/admin)
Enter credentials, **Save**, then **Test connection**. A provider shows *Connected* only after a real call succeeds.
- Google Places: key with the Places API (New) enabled. Review Google's terms on storing Places content.
- SMTP: your provider's host/port/credentials and a From address. Set sender name + postal address under Outreach → Settings.
- WhatsApp: give Meta the webhook `https://DOMAIN/api/v1/webhooks/whatsapp` and the verify token you entered. Business-initiated
  messages require templates approved by Meta.

## 6. Activate countries
Compliance → Countries. The **owner** records who reviewed the rules and confirms. Until then outreach to that country is blocked.

## 7. Backups
`scripts/backup.sh` (gzip'd `pg_dump`, verified, 14 kept, optional S3-compatible upload via `BACKUP_S3_URI`), schedule it daily
(cron). `scripts/restore.sh backup.sql.gz` restores into an **empty** database. Rehearse a restore at least quarterly.
Also back up `.env`/`SECRET_KEY` separately from the database.

## 8. Upgrades
`git pull && docker compose ... up -d --build` (the API container runs `alembic upgrade head` on start). Take a backup first.

## 9. Operations
Logs are JSON on stdout with a `request_id` (also returned as `X-Request-ID`). `GET /api/health` checks DB connectivity.
Scale the worker with `--concurrency`; run additional API replicas behind nginx (rate limits use Redis in production).

## Quick deploy options
- **Any VPS (recommended, fully documented above):** a 2 vCPU / 4 GB server with Docker, a domain pointed at it, then steps 1-7.
- **Render:** `render.yaml` at the repo root defines database, Redis, API, worker and web. Push the repo to GitHub, choose
  *New > Blueprint*, then set `PUBLIC_BASE_URL` and `CORS_ORIGINS` to the web service's URL and redeploy. Untested here; review prices.
  Set `ALLOW_OPEN_REGISTRATION=false` after creating your owner account.
