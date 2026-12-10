# Production-readiness checklist

## Done
- [x] Password hashing, rotating refresh tokens with reuse detection, CSRF header, secure cookies
- [x] Tenant isolation and RBAC, tested in every module
- [x] Input validation, parameterized SQL, upload limits, SSRF-safe fetching, robots.txt respected
- [x] Encrypted integration credentials; never logged or returned
- [x] Signed webhooks; signed unsubscribe links
- [x] Consent/suppression/country engine that fails closed; emergency stop; audit log
- [x] CSP and security headers; HSTS in production; CSV-injection defence
- [x] Request IDs, JSON logs, optional Sentry, health endpoint
- [x] Redis-backed rate limits with safe fallback; nginx edge limits
- [x] Privacy erasure and consent-retention sweep
- [x] Migrations tested up/down on PostgreSQL; backup + restore rehearsed on PostgreSQL
- [x] Load test at 20k leads; CI for tests (SQLite + PostgreSQL) and frontend build

## Before going live
- [ ] Build and run the Docker images in your environment; run `e2e/run.sh` against it
- [ ] Add password reset, MFA and lockout (see security-review.md)
- [ ] Legal review of each country's configuration, then activate
- [ ] Test every provider with **live** credentials (Places, SMTP, WhatsApp templates approved by Meta)
- [ ] Confirm Google Places storage terms; native-speaker review of Hindi/French/Spanish wording
- [ ] Schedule `scripts/backup.sh`; rehearse restore; back up `SECRET_KEY` separately
- [ ] Set `ALLOW_OPEN_REGISTRATION=false`, configure Sentry, add uptime monitoring and alerts on 5xx/worker failures
- [ ] Dependency + image scanning in CI; independent penetration test
- [ ] SPF/DKIM/DMARC on the sending domain; warm up volume gradually
