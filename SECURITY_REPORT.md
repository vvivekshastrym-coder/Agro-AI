# Agro AI — Security Hardening Report

Branch: `security/hardening` · Date: 2026-11-30

**What this covers:** the priority items of the hardening brief, mapped onto the stack this repo actually uses. The brief describes React/TanStack + Supabase Edge Functions + a lovable.app Capacitor URL. The real stack is:

- a **FastAPI** backend (`backend/app`, deployed on Vercel through `api/index.py`) that connects to Supabase Postgres as the table owner;
- static HTML pages (`index.html` is the source, and the build copies it to 17 other files);
- a Vite admin app (`admin/`);
- a Capacitor Android app (`com.agroai.kisan`, web assets from `agro-ai-app/dist`).

There are **no Supabase Edge Functions**. The "Edge Function" requirements apply to the FastAPI routes instead.

**Status legend**
- **Fixed ✔:** changed and proven by a check, which is named in the table.
- **Fixed (not applied):** written and syntax-checked, but not yet run against a live system.
- **Open:** not done.

Nothing is marked Fixed without a check.

**Verification baseline:** `pytest backend/tests` gives **298 passed, 0 failed**. Before this work, 4 tests failed for an unrelated reason: a per-process lockout leaked between tests, which commit `87798c0` fixes.

---

## Findings

| # | Sev | Finding | File(s) | Fix | Status / proof |
|---|-----|---------|---------|-----|----------------|
| 1 | **Critical** | The HS256 key that signs local session, guest and **admin** JWTs fell back to a string literal committed in source. If it was ever in use, anyone could forge a token for any user id, including admin tokens carrying `aal2`, which bypasses MFA. | `backend/app/auth/deps.py` | Removed the literal. If no secret is configured, the server now uses a random per-process key and logs a critical error. | **Fixed ✔** `bb51489`. Tests confirm that a token forged with the old literal gets 401 on `/api/admin/overview/metrics` and that legitimate tokens still work. |
| 2 | **Critical** | The CI release workflow **generated a new upload keystore on every run** with a hardcoded password and **uploaded the private `.jks` as a 90-day artifact**. `build.gradle` also fell back to the same password. | `.github/workflows/android-playstore.yml`, `android/app/build.gradle` | The keystore now comes only from GitHub secrets, and the build fails if they are missing. No password fallbacks remain, the `.jks` is never uploaded, and release builds set `debuggable false`. | **Fixed ✔** `7bd7ea7`. `gradlew :app:signingReport` shows release is unsigned when the env vars are absent, the YAML parses, and grep finds no remaining password. **ROTATE: see below.** |
| 3 | **Critical** | The `users` RLS policy "Users update own profile" allowed UPDATE of **every column**. Any signed-in Supabase user holding the public anon key could PATCH their own `role`, `is_active`, `is_verified`, `email`, `phone` or account status through the REST API. That allows privilege escalation (`users.role=admin` passes `require_role(admin)` on `/api/markets/refresh`) and bypass of suspension and parental consent. | `supabase_schema.sql:1049` | Migration 0010 revokes all browser-role writes and reads on `users`. No browser code touches `users`. | **Fixed (not applied)** `5982176`. Syntax checked with `pglast`, the PostgreSQL parser. **Apply it** (see Manual steps). |
| 4 | **High** | RLS state is unknown for roughly 35 of 90 ORM tables. They are not in any SQL file, and tables created without RLS are fully exposed through the REST API. Two WIP tables in migration 0009 also lack RLS. | `supabase/migrations/*`, `backend/app/database/*_migration.py` | Migration 0010 enables RLS on **every** `public` table (default deny), revokes all `anon` writes, and adds owner-only `chat_messages` and authenticated-read `pest_reports` (without exposing `user_id`). It also prints which tables have no policy. | **Fixed (not applied)** `5982176`. The FastAPI backend is the table owner, so it is unaffected. |
| 5 | **High** | Account takeover via linking: on first sign-in with a new provider id, the server attached the session to any existing account with the same `email` claim, even when the provider had not verified that email. Firebase allows unverified email/password sign-ups. | `backend/app/auth/deps.py` | Google and Firebase emails are used for linking only if `email_verified=true`. Our own Supabase tokens are trusted (requires "Confirm email" ON). | **Fixed ✔** `2b47b69`. A test shows an attacker token with an unverified victim email does not get the victim's account. |
| 6 | **High** | The public farmer page linked staff to the Admin Console (`/admin/`). The same pages are bundled into the mobile build. | `index.html` + 17 generated copies | Removed the card. Admin remains gated server-side by `require_admin`: AdminUser record, session version, lockdown, MFA (`aal2`) and module permissions. | **Fixed ✔** `664093f`. grep finds 0 occurrences in all 18 files. |
| 7 | Medium | CORS trusted every `*.vercel.app`, `*.web.app` and `*.firebaseapp.com` origin (anyone can host there) and allowed `http://localhost` in production. Auth uses bearer headers, not cookies, so the impact is limited. | `backend/app/main.py` | Allows only `agroai.live` subdomains, the explicit Firebase project and Capacitor origins. Localhost is allowed only outside production. | **Fixed ✔** `2b47b69`. 8 origin tests pass. |
| 8 | Medium | Google ID tokens minted for **any** third-party OAuth client were accepted when `GOOGLE_CLIENT_IDS` was unset (token replay). | `backend/app/auth/deps.py` | Removed that fallback. | **Fixed ✔** `2b47b69`, with a test. |
| 9 | Medium | OTP sends were limited per phone only, so one client could cycle through many numbers (SMS pumping and cost abuse). | `backend/app/routers/auth.py` | Added a per-IP hourly cap (`OTP_IP_MAX_SENDS_PER_HOUR`, default 10) with a generic error. | **Fixed ✔** `ca5bc91`, with a test. The cap is per process, so on serverless it is best-effort; the per-phone database limits remain authoritative. |
| 10 | Medium | Android allowed mixed content and had a cleartext exception for a LAN IP (`192.168.31.86`). A remote `server.url` could point anywhere. | `capacitor.config.ts`, `network_security_config.xml` | `allowMixedContent: false`, the LAN exception is removed, and production builds reject any `CAPACITOR_SERVER_URL` other than agroai.live. | **Fixed ✔** `7bd7ea7`. tsc passes. |
| 11 | Medium | `.gitignore` missed `.env.*` variants and signing material (`*.keystore`, `*.p12`, `*.pem`). | `.gitignore` | Added them, with `!.env.example` kept trackable. | **Fixed ✔** `61bbebd`, checked with `git check-ignore`. |
| 12 | Medium | There was no CI for tests, secret scanning or dependency audits. | `.github/` | Added `security.yml`: gitleaks on full history, a VITE_/NEXT_PUBLIC_ secret-name guard, pytest, pip-audit, and admin + app build with `npm audit --audit-level=high`. Also added Dependabot. | **Fixed** `36879ba`. The guard script was tested (passes clean and fails on a planted name) and the YAML parses. **Not yet run on GitHub.** The app's npm-audit job will **fail** until the firebase/vite majors are upgraded (#17). |
| 13 | **High (WIP)** | The new driver-document upload (`POST /upload-document`) is **unauthenticated** and saves KYC files (licence, RC and others) to `uploads/`, which the WIP `main.py` serves **publicly** at `/uploads`. Vercel's filesystem is also read-only and ephemeral. | `backend/app/routers/logistics_partners.py` (uncommitted), WIP `main.py` | The new `/drive` flow (branch `feature/driver-registration`) has authenticated uploads, a private bucket, 5-minute audit-logged signed URLs, magic-byte checks and EXIF stripping. In your **uncommitted WIP** I also made `upload-document` require sign-in and store privately (`private:` refs plus an admin `/admin/document-link`), removed the public `/uploads` mount, and switched the WIP admin links to signed links. | **Fixed** for `/drive` (tests: unauthenticated upload 401, cross-driver read 404). The WIP changes are **uncommitted and yours to review**. The WIP *individual-driver* form still accepts anonymous submissions with raw `bank_details`; retire it in favour of `/drive`. |
| 14 | Medium | Anyone can file a web deletion request for **another** person's phone or email. The response is generic (good), but nothing verifies ownership and there is no rate limit. | `backend/app/routers/auth.py` `/delete-account-request` | Require an OTP to the identifier before queueing, plus a rate limit. | Open |
| 15 | Medium | Account deletion (`DELETE /api/auth/me`) anonymises the main tables but does not delete Supabase Auth users or uploaded files, and does not ask for re-authentication. | `backend/app/routers/auth.py` | Add re-authentication, file and storage purge, and deletion of the Supabase Auth user. Then test end to end. | Open, not tested end to end. |
| 16 | Medium | The CSP allows `'unsafe-eval'` and `'unsafe-inline'` for scripts. | `vercel.json`, `backend/app/main.py` | Remove `unsafe-eval` once you confirm no dependency needs it. Moving inline scripts to files allows dropping `unsafe-inline`. | Open; needs a browser regression pass. |
| 17 | Medium | npm audit reports high findings. Root: 24 high (firebase, prisma, `@lovable.dev/mcp-js`, vite, zod…). `agro-ai-app`: 5 high (firebase → grpc/firestore, vite). `admin`: 0 high. | `package-lock.json` files | Applied the semver-compatible fixes to `agro-ai-app` (6 → 5 high; build verified). The rest need **major** upgrades. | Partly fixed `2d88dd0`. pip-audit **was not run locally**; it runs in CI. |
| 18 | Low | Release R8/minify is off (`minifyEnabled false`). | `android/app/build.gradle` | Turn it on after an on-device regression pass of a minified build. | Open (not changed blind). |
| 19 | Low | The attestation-failure message echoes internal reason text to clients. | `backend/app/main.py` (`APP_ATTESTATION_FAILED`) | Return a generic message and log the reason. | Open |
| 20 | Info | The Android `appId` is `com.agroai.kisan`, not `live.agroai.app`. | `capacitor.config.ts` | **Do not change it** if a Play listing exists: the appId is permanent per listing. | No change |
| 21 | **High** | **Admin MFA is not enforced** unless `ADMIN_MFA_REQUIRED=true` is set. `_is_mfa_enforced` checks that env var, so a stolen admin password or session is enough today. | `backend/app/routers/admin.py` | Enrol TOTP for all staff in Supabase Auth, then set `ADMIN_MFA_REQUIRED=true` in Vercel. | Open (manual step) |
| 22 | Low | Outside production, `require_admin` promotes the **first** caller to super admin when none exists (dev bootstrap). Production refuses this, and `_is_prod_env` treats any Vercel deployment as production. | `backend/app/routers/admin.py` | Never point a non-Vercel server at the production database. | Documented |

Checked and found **already OK**:
- Admin routes enforce `require_admin` server-side with an audit log of unauthorized attempts.
- The Razorpay webhook verifies its HMAC signature and dedupes by event id.
- Phone OTP: 6 digits, 5-minute expiry, 3 attempts, single use, HMAC-hashed, 60 s cooldown enforced server-side.
- Production disables `/api/docs`.
- `allowBackup="false"` with data-extraction rules; network config trusts system CAs only.
- Unhandled exceptions return a generic 500.
- `.env` files were never committed (checked with `git log --all`).

---

## ROTATE NOW (names only)

1. **Android upload key** (`agroai-upload-key.jks`, `KEYSTORE_PASSWORD`, `KEY_PASSWORD`). The password has been in git history since 2026-10-17, and CI uploaded the private key as an artifact.
   1. Generate a new upload key offline.
   2. In Play Console, go to App integrity → **Request upload key reset**.
   3. Delete the old `AgroAI-Google-Play-Store-Bundle-AAB` workflow artifacts in GitHub Actions.
2. **`SERVER_SESSION_SECRET`.** Confirm it is set in Vercel Production *and* Preview (at least 32 random characters). If it was ever unset, deployments were signing with the published literal. Setting a new value logs everyone out once, which is expected. Use a dedicated value; don't rely on the `SUPABASE_SERVICE_ROLE_KEY` fallback.
3. **Any key you have pasted into a chat or tool.** Local `.env` contains, by name: `GOOGLE_CLIENT_SECRET`, `RAZORPAY_KEY_SECRET`, `SUPABASE_SECRET_KEY`, `TWILIO_AUTH_TOKEN`, `SUPER_ADMIN_PASSWORD`, `SERVER_SESSION_SECRET`. None appear in git history according to my pattern scan, but **gitleaks itself has not run yet**; the first CI run is the real check.
4. The Firebase web and Android API keys in `firebase.ts`, `firebase.js` and `google-services.json` are public by design. **Restrict** them (below) rather than rotating them.

## MANUAL STEPS

**Supabase** (project `agro-ai-app`, currently **paused**). Resume it first, then:
1. Apply `supabase/migrations/0010_security_rls_hardening.sql` after 0009. Read the `NOTICE` output listing default-deny tables, and confirm the app's Pest Radar and AgroGPT history still work.
2. Run the Security Advisor. Today's run returned no findings, but the project was paused, so that result is not evidence.
3. Auth → Providers → Email: **Confirm email ON**. Finding #5 relies on this.
4. Auth: set OTP expiry to 300 s or less, enable leaked-password protection, enable MFA (TOTP) for admin accounts, and set **Redirect URLs** to exact entries only: `https://agroai.live/**`, `https://www.agroai.live/**`, the Capacitor scheme, and `http://localhost:5173` for dev only.
5. Enable PITR or daily backups, and test one restore.

**Vercel**
1. Set `SERVER_SESSION_SECRET` (see ROTATE).
2. If `ALLOWED_ORIGINS` is set, it **replaces** the defaults. Make sure it includes `capacitor://localhost` and `https://localhost`, or the Android app gets CORS errors. Your local `backend/.env` value lacks them.
3. Set `GOOGLE_CLIENT_IDS` to your exact OAuth client ids.

**GitHub**
1. Add Actions secrets `ANDROID_KEYSTORE_BASE64`, `KEYSTORE_PASSWORD`, `KEY_ALIAS` and `KEY_PASSWORD`. Without them, the Android workflow now fails on purpose.
2. Enable Dependabot alerts and secret scanning with push protection.

**Google Cloud**
1. Restrict the Firebase/Maps browser key by HTTP referrer (`agroai.live/*`, `www.agroai.live/*`) and to the APIs you actually use.
2. Restrict the Android key by package `com.agroai.kisan` plus the **Play App Signing** SHA-1.
3. Restrict the OAuth client's redirect URIs to the exact handlers.

**Play Console**
1. Enrol in Play App Signing.
2. Fill in Data Safety from the real data list.
3. Set the privacy policy URL (`/privacy`) and the web deletion URL (`/delete-account`).

**AI provider:** set a monthly spend limit and alerts.

---

## Before / after checklist (priority list from the brief)

| Priority item | Before | After |
|---|---|---|
| Hide and server-protect `/admin/` | Public link; server gate OK | Link removed ✔; server gate unchanged ✔ |
| RLS on every table | Unknown for about 35 tables; `users` self-escalation | Migration 0010 written and syntax-checked; **apply pending** |
| Server-side pricing / idempotency | Not audited in this pass | Open |
| API (the brief's "Edge Functions"): auth, CORS, raw errors, rate limits | Forgeable tokens; wide CORS; per-phone-only OTP limits | Fixed ✔ (#1, #5, #7, #8, #9); attestation message is still open (#19) |
| Secrets out of git, keys restricted | `.env` already ignored; keystore password and CI key leak | Fixed ✔; rotation and key restriction are manual |
| Capacitor URL, allowBackup, release signing | Mixed content, LAN cleartext, leaked signing | Fixed ✔ (`allowBackup` was already off); R8 still open |
| Account deletion tested end to end | Partial | Open (#14, #15) |

**Not covered in this pass** (from brief sections 5–11):
- AI prompt-injection review and pesticide advisory notices
- EXIF GPS stripping on leaf-scan uploads
- Storage bucket policies
- Sentry/monitoring
- Age-gate and cookie-banner verification
- Mart/logistics pricing and Trip PIN review

The driver-document storage items (#13) are being handled in Driver Registration Phase 1.
