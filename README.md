# LeadPilot AI

International B2B lead discovery and sales intelligence for **India, the United States and Canada**, built around one rule:
**accuracy and consent before volume.** Every business keeps its source and collection date, nothing is marked verified
until evidence supports it, every recommendation shows the evidence behind it, and nobody is contacted without recorded,
evidence-backed consent that passes the country's rules.

## What is in the box (all seven phases)

| Phase | Delivered |
|---|---|
| 1 Core | Auth (rotating refresh tokens), organizations with strict tenant isolation, roles, schema + migrations, CSV/XLSX import, deduplication, search/filters, dashboard, audit log |
| 2 Discovery | Google Places connector, discovery campaigns and jobs (Celery or inline), place-ID deduplication, provider-earned verification, email-domain (MX) checks, freshness sweep, encrypted integration credentials with real connection tests, API-usage logging |
| 3 Intelligence | SSRF-safe, robots.txt-respecting website analyzer; technology detection; evidence signals; five opportunity analysts + a sales-intelligence agent; explainable 0-100 score with custom weights; provider-independent LLM layer (optional, output-validated); PageSpeed (optional) |
| 4 CRM | Pipeline board, deals (country currency, never mixed), activities, tasks, notifications, analytics reports, CSV/Excel export with permission control and formula-injection defence |
| 5 Outreach | Factual message generator (10 types, en/hi/fr/es), templates, campaigns, mandatory review/approve, SMTP and WhatsApp Cloud API connectors, scheduling, rate limits, signed webhooks, reply tracking, one-click unsubscribe, emergency stop |
| 6 Compliance | Per-country rule engine (CASL expiry, WhatsApp opt-in, US email vs text/call split), country activation gated on a recorded legal review, send windows |
| 7 Production | Request IDs + JSON logs, Sentry hook, Redis rate limits, CSRF header, CSP, privacy erasure, retention sweep, nginx + prod compose, backup/restore scripts, performance test |

## Run it

```bash
cp .env.example .env        # set POSTGRES_PASSWORD and SECRET_KEY
docker compose up --build   # web http://localhost:3000   API docs http://localhost:8000/api/docs
```
Without Docker: see `docs/deployment.md`. Production: `docs/deployment.md` (nginx, TLS, worker, backups).

First steps in the app: create a workspace → **Integrations** (add and *test* Google Places and, for sending, SMTP) →
**Discovery** or **Find leads → Import** → open a lead → **Intelligence → Analyse** → **Outreach** tab → review/approve →
**Compliance → Countries** (an owner records the legal review) → send.

## Verification performed

| Check | Result |
|---|---|
| Backend tests (SQLite) | 117 passing |
| Backend tests (PostgreSQL 16) | full suite passing (migration test is SQLite-based) |
| Migrations 0001-0004 | up / down / up verified on PostgreSQL 16 (35 tables) |
| Backup then restore into a fresh DB | verified on PostgreSQL 16 (35 tables, revision 0004) |
| Frontend | `tsc --noEmit` clean, production build clean (13 routes) |
| Browser end-to-end (Playwright, real API + web, mock Google Places) | passes: signup, integrations, discovery, analysis, CRM, outreach block + activation, emergency stop, analytics export |
| Load (20,000 leads, PostgreSQL) | list/filter 12-16 ms, search 52 ms, dashboard 120 ms, reports 98 ms (p50, single process) |

Your ten acceptance criteria map to tests: dedup (`test_import_dedupe`), unreachable sites never verified and evidence required
(`test_intelligence`), contacts without eligibility never sent / opt-outs always suppressed / emergency stop / API usage logged
(`test_outreach`), tenant isolation (`test_tenant_audit_dashboard` and per-module org-scope tests), API failures never create
leads (`test_discovery`).

## Not done, and not verified

Read `docs/known-limitations.md`. The important ones: Docker images were not built or run in the sandbox (no Docker there);
no password reset / MFA yet; the country rules are starting points, **not legal advice**; Google Places, SMTP, WhatsApp and LLM
connectors are tested against mocks, **not against live accounts** (they report "not connected" until you add real credentials
and the live test passes); only Google Places and CSV/Excel are implemented as discovery sources.

## Layout
`backend/` FastAPI, SQLAlchemy, Alembic, Celery · `frontend/` Next.js + Tailwind + Recharts · `infra/` nginx, Postgres init ·
`scripts/` backup/restore · `e2e/` browser journey · `docs/` deployment, security, compliance, API (`openapi.json`)
