# Agro AI — Authentication, OTP Verification & Identity Linking (`docs/AUTH_VERIFICATION.md`)

## 1. Architecture Overview

Agro AI enforces server-side verification across both the website (`index.html`, `drive.html`) and the Capacitor Android app (`agro-ai-app`) using a single shared identity table (`public.users`) and backend verification endpoints:

| Endpoint | Purpose |
|---|---|
| `GET /api/auth/otp-config` | Public channel health (`sms_degraded`, `email_degraded`), 60s cooldown, 6-digit length, 10-min expiry, support email |
| `POST /api/auth/phone-otp/send` | Validates `+91` 10-digit Indian mobile (`^[6-9]\d{9}$`), enforces 60s cooldown + per-phone/per-IP limits + temporary lockout, dispatches SMS OTP, records provider health |
| `POST /api/auth/phone-otp/verify` | Verifies 6-digit SMS OTP (10-min expiry, max 5 attempts, constant-time HMAC compare, single-use); supports `intent="link"` for authenticated account linking |
| `POST /api/auth/email-otp/send` | Validates email, enforces 60s cooldown + per-email/per-IP limits, dispatches bilingual (English + Kannada) 6-digit Email OTP via custom SMTP (or Supabase Auth fallback), non-enumerating response |
| `POST /api/auth/email-otp/verify` | Verifies 6-digit Email OTP (10-min expiry, max 5 attempts, lockout + audit log, single-use); supports `intent="link"` for authenticated account linking |
| `GET /api/auth/me` | Returns verified user profile + real Account Security state (`sign_in_method`, `phone_verified`, `email_verified`, `google_linked`, masked phone/email) |
| `GET /api/auth/validate-redirect` | Enforces strict redirect origin/path allow-list against open redirects |
| `GET /api/admin/auth/provider-health` | **Super Admin only** — real database telemetry (`total_sends`, `total_successes`, `total_failures`, `consecutive_failures`, `sms_degraded`) |

---

## 2. Verification & Role Rules

- **Farmers**: Either a verified mobile number (`phone_verified_at`) **or** a verified email (`email_verified_at` / Google OAuth) grants full access to farm features. `"Explore as Guest Farmer"` is available **only** when the Farmer intent is selected (never for Drivers or Mart Sellers).
- **Drivers (`/api/drivers/me/submit`) & Mart Sellers (`/api/mart/v1/seller/me/submit`)**:
  - May sign in via Email OTP or Google when SMS is unavailable and save draft progress across registration steps.
  - Final submission is **blocked server-side** (`403 PHONE_VERIFICATION_REQUIRED`: `"Verify your mobile number to submit…"`) until a 10-digit Indian mobile number is verified via SMS OTP. Unverified phone numbers are never marked verified.
- **Zero Duplicate Accounts**:
  - Adding a mobile number to an Email/Google account or adding an email address to a Mobile account uses authenticated OTP verification (`intent="link"` with `Authorization: Bearer <token>`), attaching `phone_verified_at` / `email_verified_at` to the **same `users.id`** record and rejecting cross-account collisions (`409 IDENTITY_ALREADY_IN_USE`) rather than silently merging unverified strings.

---

## 3. Environment Secret Names (Configure in Vercel / Server Env — Never Commit Values)

### SMS Provider (choose one production provider)
- **MSG91 (Recommended for India DLT)**: `SMS_PROVIDER=msg91`, `MSG91_AUTH_KEY`, `MSG91_TEMPLATE_ID`, `MSG91_SENDER_ID`
- **2Factor.in**: `SMS_PROVIDER=2factor`, `TWOFACTOR_API_KEY`, `TWOFACTOR_TEMPLATE_NAME`
- **Twilio (Paid + India Geo-Permissions + DLT)**: `SMS_PROVIDER=twilio`, `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_PHONE_NUMBER` (or `TWILIO_MESSAGING_SERVICE_SID`)
- **Supabase Auth SMS Delegation (optional)**: `SUPABASE_AUTH_SMS_ENABLED=true`, `SUPABASE_URL`, `SUPABASE_ANON_KEY`

### Custom Email SMTP (Required for Production Email OTP)
- `SMTP_HOST`
- `SMTP_PORT` (e.g. `587` STARTTLS or `465` SSL)
- `SMTP_USER`
- `SMTP_PASSWORD`
- `SMTP_FROM_EMAIL` (e.g. `no-reply@agroai.live`)
- `SMTP_FROM_NAME` (`Agro AI`)
- `SMTP_USE_TLS` (`true`)

### Optional Security & Play Store Review
- Cloudflare Turnstile (after repeated OTP sends): `TURNSTILE_SECRET_KEY`, `TURNSTILE_SITE_KEY` / `VITE_TURNSTILE_SITE_KEY`
- Controlled Google Play Reviewer Account: `PLAY_REVIEWER_ENABLED` (`true` only during review), `PLAY_REVIEWER_PHONE`, `PLAY_REVIEWER_EMAIL`, `PLAY_REVIEWER_OTP_CODE`

---

## 4. Supabase Auth Bilingual Email OTP Template (`{{ .Token }}`)

When configuring `Supabase Dashboard > Authentication > Email Templates > Magic Link / OTP`, paste:

```html
<h2>🌾 Agro AI — Verify your email / ನಿಮ್ಮ ಇಮೇಲ್ ಪರಿಶೀಲಿಸಿ</h2>
<p>Your 6-digit verification code is: <strong>{{ .Token }}</strong></p>
<p>This code expires in <strong>10 minutes</strong>. If you did not request this, ignore this email.</p>
<hr />
<p>ನಿಮ್ಮ Agro AI 6-ಅಂಕಿಯ ಪರಿಶೀಲನಾ ಕೋಡ್: <strong>{{ .Token }}</strong></p>
<p>ಈ ಕೋಡ್ <strong>10 ನಿಮಿಷಗಳಲ್ಲಿ</strong> ಅವಧಿ ಮೀರುತ್ತದೆ. ನೀವು ಇದನ್ನು ವಿನಂತಿಸದಿದ್ದರೆ, ಈ ಇಮೇಲ್ ಅನ್ನು ನಿರ್ಲಕ್ಷಿಸಿ.</p>
```
