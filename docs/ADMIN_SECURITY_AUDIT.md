# Admin console security audit and hardening

Scope: `/admin` SPA and every `/api/admin/*` route. Stack: FastAPI + SQLAlchemy + Postgres (Supabase), React/Vite admin SPA, deployed on Vercel.
(The request assumed Next.js/Zod/Upstash; the equivalents here are an ASGI gate, Pydantic `extra="forbid"`, and DB-backed counters.)

## 1. Findings (before)

| # | Finding | Severity |
|---|---------|----------|
| 1 | A farmer token reaching `/api/admin/me` got **403 `ADMIN_FORBIDDEN`**, confirming the route exists and the token was valid. Unauthenticated calls got 401. Both leak. | Medium |
| 2 | Admin API accepted **any provider token** (Supabase/Google/Firebase) and checked the role afterwards. Authorisation was only inside each route dependency, not a central gate. | Medium |
| 3 | Admin session JWT stored in **`localStorage`** (script-readable; any XSS = account takeover). Supabase password fallback existed as a second login path that skipped the backend lockout and MFA. | High |
| 4 | **MFA was optional** (`mfa_enforced` flag, off by default), and the SPA MFA step used Supabase factors that the backend login never issued. | High |
| 5 | Login lockout was an **in-memory dict**: it resets per serverless instance and per cold start, so it is effectively no lockout on Vercel. | High |
| 6 | Audit logs stored the proxy IP (or blank "—"): `request.client.host` instead of the real client; no user-agent/geo. | Medium |
| 7 | Request bodies accepted unknown fields (mass-assignment surface, e.g. `{"role":"SUPER_ADMIN"}`). | Medium |
| 8 | No CSRF defence (not needed with bearer headers, but required once cookies are used). | n/a |
| 9 | Postgres: `mandi_prices_admin_write` policy let any signed-in Supabase user whose `users.role='admin'` **write prices through PostgREST**, bypassing gate, MFA, allow-list and audit. Admin-only tables had no explicit REVOKE from `anon`/`authenticated`. | High |
| 10 | `admin_audit_logs` was mutable (an admin DB role could UPDATE/DELETE). | Medium |
| 11 | Frontend/back-end contract bugs: Users page sent `{verified}`/`{suspended}` while the API expects `{is_verified}`/`{is_active, reason}`: the actions silently failed. | Low |

**Could a farmer token reach `/api/admin/me` or read admin data?** It could reach the route (and learn it exists), but every admin dependency re-checked the `admin_users` row, so no admin data was readable with a farmer token. The exposure was the information leak (1, 2) and, via PostgREST, finding 9 (price writes) if the attacker held a Supabase session for a user whose `users.role` was `admin`.

## 2. What changed

**Gate (`backend/app/auth/admin_security.py: admin_gate`)**: ASGI middleware in front of every `/api/admin/*` request.
- No token, bad signature, expired, non-admin, deactivated admin, or revoked `session_version` all return the same `404 {"detail":"Not Found"}` with `Cache-Control: no-store`.
- Cryptographic verification plus a database check that an active `admin_users` row exists and `sv` matches `session_version` on every request.
- Only login/MFA/logout/request-access routes are public. Per-route `require_admin` remains as a second layer (real admins lacking a role still get 403 so the UI can explain).
- Repeated invalid tokens from one IP: 5 per 15 min then `429` + `Retry-After`.

**Sessions**: HttpOnly + Secure + `SameSite=Strict` cookie `agro_admin_session` (Path `/api/admin`); sliding idle timeout 20 min (`ADMIN_SESSION_IDLE_SECONDS`, clamped 5-30 min), absolute 8 h. "Revoke all admin sessions" bumps `session_version`, checked on every request, and clears cookies.
**CSRF**: double-submit token (`agro_admin_csrf` cookie + `X-CSRF-Token` header) plus Origin/Referer check on every state-changing request authenticated by cookie.
**MFA**: mandatory TOTP in production (RFC 6238, ±1 step, replay-protected, secret Fernet-encrypted in new `admin_mfa_factors`). First login enrols; later logins require the code. Optional `ADMIN_MFA_ENROLLMENT_KEY` stops someone who only knows the password from enrolling first.
**Rate limiting**: DB-backed (`api_rate_limits`, shared across instances): 5 failed logins / 15 min per account, 20 per IP, same for MFA codes; generic "Invalid email or password." message; `Retry-After` on 429.
**Real IP / UA / geo**: `x-vercel-forwarded-for`, `x-real-ip`, `x-forwarded-for` (and `cf-connecting-ip` only with `ADMIN_TRUST_CF_HEADER=true`) are trusted **only** on Vercel or with `TRUST_PROXY_HEADERS=true`. Audit rows now carry IP, user-agent and geo (`x-vercel-ip-country/region/city`). `ADMIN_ALLOWED_IPS` (CIDR list) is optional; an invalid value fails closed.
**Payloads**: all admin write bodies use `extra="forbid"`; unknown fields return 422.
**Headers** on admin paths: CSP (`default-src 'none'`, `script-src 'self'`, `frame-ancestors 'none'`...), `X-Frame-Options: DENY`, HSTS 2 y + preload, `nosniff`, `Referrer-Policy: no-referrer`, COOP/CORP, restrictive Permissions-Policy.
**Database** (`supabase/migrations/0022_admin_security_hardening.sql`, also auto-applied once at Postgres startup as `admin_security_v1`): RLS enabled and all `anon`/`authenticated` grants + policies removed on admin-only tables; `mandi_prices_admin_write` dropped (prices stay publicly readable, never writable); `admin_audit_logs` is append-only via triggers (UPDATE/DELETE/TRUNCATE raise for every role, except the FK `ON DELETE SET NULL` of `actor_id`).
**Frontend**: cookie sessions (`credentials: 'include'`, CSRF header), token removed from `localStorage`, Supabase password fallback removed, TOTP verify + first-time enrolment UI, users-page payload bug fixed.

## 3. Rollout (read before merging to `main`)

MFA becomes mandatory in production and the login response no longer returns a token. **The next admin login will require TOTP enrolment.**
1. Set a **strong `SUPER_ADMIN_PASSWORD`** in Vercel (the current one is short and has been shared in chat: rotate it).
2. Set `ADMIN_MFA_ENROLLMENT_KEY` (any long random string) so only you can enrol the first authenticator.
3. Deploy, sign in, enrol. Keep the secret/backup in a password manager.
4. Optional: `ADMIN_ALLOWED_IPS` for office/VPN ranges.

Recovery if the phone is lost: another super admin calls `POST /api/admin/mfa/reset`; for the head admin delete that user's row in `admin_mfa_factors` (SQL editor), then log in and re-enrol.

## 4. Env vars

`ADMIN_ALLOWED_IPS`, `ADMIN_MFA_REQUIRED` (default true in prod), `ADMIN_MFA_ENROLLMENT_KEY`, `ADMIN_SESSION_IDLE_SECONDS`, `ADMIN_REQUIRE_LOCAL_SESSION` (force strict mode outside prod), `ADMIN_AUDIT_STORE_RAW_IP` (default true; set false to store a redacted form), `TRUST_PROXY_HEADERS`, `ADMIN_TRUST_CF_HEADER`, `ADMIN_LOGIN_RETURNS_TOKEN` (non-browser clients only).

## 5. Known limits

- The `/admin` **HTML/JS shell must stay public** (the login form lives in it) unless `ADMIN_ALLOWED_IPS` is set or Vercel Firewall rules restrict it; it contains no secrets and every data route is gated.
- Revoking sessions covers backend-issued sessions. Supabase-issued sessions are no longer accepted by the admin API in production (`strict_local_sessions`).
- No passkey/WebAuthn yet (TOTP only).
- Raw IP storage is on by default for forensic value; consider your privacy policy / retention before leaving it on.
- Postgres hardening runs at startup but the SQL file should also be applied/reviewed manually; verification queries are at the bottom of 0022.

## 6. Tests

`backend/tests/test_admin_hardening.py` (14 tests: gate 404s, farmer token, revocation, allow-list, probe lockout, login lockout, cookie flags + CSRF, mass-assignment, TOTP vectors/replay/enrol flow, audit IP/UA, spoofed-header handling). Full suite: 493 passed.
