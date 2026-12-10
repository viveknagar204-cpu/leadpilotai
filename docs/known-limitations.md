# Known limitations (what is NOT built or NOT verified)

## Not implemented
- **Discovery sources:** only Google Places and CSV/Excel upload. No LinkedIn data access, Meta APIs, licensed B2B databases,
  industry directories, government datasets, competitor research or website-based company discovery.
- **Website analysis:** HTTP fetch + HTML parsing of the **homepage only**. No Playwright rendering, so "mobile" means the viewport
  meta tag (plus optional Google PageSpeed score), not a rendered layout inspection. No multi-page crawl.
- **Account security:** no password reset, email verification, MFA or account lockout.
- **Email tracking:** SMTP acceptance only. No bounce/open/click tracking or inbox (IMAP) reply capture; log email/LinkedIn replies manually
  (Outreach → API `POST /outreach/replies`). WhatsApp delivery and replies are tracked via webhook.
- **pgvector:** the extension is installed by the DB image but unused.
- **Object storage:** exports are streamed; the app stores no files in S3 (backups can be uploaded to S3-compatible storage).
- **UI:** English only (messages can be generated in English, Hindi, French, Spanish). No geographic map view. The `teams` table exists
  but there is no team-grouping UI. No billing/plans for multi-customer SaaS.
- **Calendar/meetings:** meetings are tasks/activities; no calendar integration. Lead stages are set manually except those the system
  sets on events (analysed, contacted, interested, not interested, won, lost).
- **n8n:** the platform emits events (`lead.hot`, `reply.received`); workflows themselves are built in n8n.

## Not verified
- Docker images and compose files were **not built or run** (no Docker in the build sandbox). Everything was verified natively.
- Google Places, SMTP, WhatsApp, PageSpeed and LLM integrations were tested against **mock servers**, not live accounts.
- Non-English message wording and the country rules need review by a native speaker / counsel respectively.
- Load was tested single-process at 20,000 leads. Free-text search uses `LIKE` (52 ms at 20k); add a `pg_trgm` index beyond ~100k leads.
