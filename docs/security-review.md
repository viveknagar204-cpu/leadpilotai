# Security review (self-assessment, not a third-party audit)

| Area | Implementation | Evidence |
|---|---|---|
| Passwords | bcrypt (cost 12) over SHA-256 prehash (removes 72-byte truncation); min length 10; identical error + timing path for unknown users | `test_auth` |
| Sessions | 15-min JWT access token held in memory only; refresh token = random 48 bytes, stored hashed, httpOnly + SameSite=Strict + path-scoped cookie, rotated on use, **reuse revokes the whole family**; refresh/logout also require `X-LeadPilot-Client` header | `test_auth` |
| AuthZ | Role and org are read from the DB on every request (never trusted from the token); five roles; sensitive actions admin/owner only | `test_auth::test_role_permissions`, `test_outreach::test_only_managers_send_and_only_admins_stop` |
| Tenant isolation | Every query is scoped by `org_id`; cross-org IDs return 404; covered per module | `test_tenant_audit_dashboard`, org-scope tests in every phase |
| Input validation | Pydantic on every body, bounded lists/lengths, file size/row caps, parameterized SQL only | import + schema tests |
| SSRF | Website fetcher resolves DNS and allows **public IPs only**, re-checks every redirect hop, size/time limits, robots.txt honoured | `test_private_addresses_are_never_fetched`, `test_redirect_to_private_host_is_blocked` |
| Secrets | Integration credentials Fernet-encrypted, never returned, never logged (httpx logging silenced); production refuses weak `SECRET_KEY`/insecure cookies | `test_credentials_are_encrypted_and_never_returned` |
| Webhooks | WhatsApp payloads processed only with a valid HMAC-SHA256 signature for that org's app secret; unsubscribe links are HMAC-signed | `test_webhook_verification_handshake_and_signature_enforcement` |
| XSS / CSP | React escaping; CSP, X-Frame-Options, nosniff, Referrer-Policy, Permissions-Policy on the web app; HSTS in production | build + e2e under CSP |
| CSV injection | Exports prefix cells starting `= + - @` | `test_export_permissions_audit_and_formula_injection_defence` |
| Rate limiting | Auth + unsubscribe endpoints: in-process or Redis (falls back safely if Redis is down); nginx edge limits | `test_redis_rate_limiter_and_fallback` |
| Auditability | Audit log for auth, imports, edits, integrations, consent/suppression, outreach (sent/blocked), exports, erasures (value fingerprinted, never raw) | various |
| Privacy | Erasure workflow, consent retention sweep, suppression kept by default | `test_privacy` |

## Known gaps (fix before a public launch)
No password reset, email verification or MFA; no account lockout (only rate limits); audit log is append-only by convention, not
enforced by the database; the in-process limiter is per instance when `RATE_LIMIT_BACKEND=memory`; dependency/image vulnerability
scanning and an independent penetration test have not been done; `FORWARDED_ALLOW_IPS=*` assumes the API is reachable only via nginx.
