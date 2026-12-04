# OTP Verification Diagnosis (`OTP_DIAGNOSIS.md`)

## 1. Inspected Code Paths

- **Website (`index.html` & mirrored static entry points)**:
  - Login view (`data-view="auth-welcome"`) shows the `"I am signing in as"` Farmer/Driver intent toggle, `"Continue with Google"`, fixed `+91` phone input + `"Send OTP"` (`startPhoneOtp()` -> `POST /api/auth/phone-otp/send`), and `"Explore as Guest Farmer"`.
  - **Missing Email OTP**: No `"Verify with Mobile (OTP)"` / `"Verify with Email (OTP)"` selector or 6-digit email verification existed on the website.
  - **Profile placeholders**: `More > Profile > Login & security` rendered static `"Sign-in method: Not signed in"` (`#acctMethod`) and `"Two-factor verification: —"` (`#acctVal2fa`) placeholders, without separate `Mobile`, `Email`, or `Google` verification states or `"Add email"` / `"Add mobile"` linking flows.
- **Driver Portal (`drive.html`, `js/driver/driver-app.js`, `backend/app/routers/drivers.py`)**:
  - Web users are routed to `/login?as=driver`; Capacitor native users call `/api/auth/phone-otp/send`.
- **Android Capacitor / React App (`agro-ai-app/src/lib/useAuth.ts`, `src/pages/Login.tsx`, `src/pages/FarmerProfile.tsx`)**:
  - Previously mixed FastAPI `/api/auth/phone-otp/*` with direct Supabase Auth calls via a `sessionStorage` flag, causing verifier mismatches and bypassing server rate limits.
  - Resend countdown in `Login.tsx` reset to `30s` on resend (`setResendTimer(30)`) instead of matching the `60s` server cooldown, and lacked the Farmer/Driver toggle and segmented Mobile/Email tabs on the main card.
- **Backend & Edge Functions**:
  - No `supabase/functions/` Edge Functions exist in this repository; server-side auth lives in `backend/app/routers/auth.py`, `backend/app/auth/deps.py`, and `backend/app/services/sms_service.py`.

---

## 2. Root Cause of the Broken Phone OTP

Users on `https://agroai.live` received:
> `"SMS verification is temporarily unavailable for this number. Please try again later or continue as Guest Farmer."`

### Confirmed Causes in Code & Configuration
1. **Catch-all & Trial/Region/DLT Rejection in `backend/app/services/sms_service.py`**:
   - Line 193 of `sms_service.py` returned that exact message whenever Twilio returned a non-2xx response outside a narrow list of 5 error codes, and lines 174–190 returned `"…continue as Guest Farmer"` for Twilio trial-unverified destinations (`21608`), disabled India geo-permissions (`21408`), and auth/credit suspension (`20003`).
   - Only Twilio environment variable **names** (`TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_PHONE_NUMBER`) are present in deployment settings. Indian DLT-compliant SMS provider keys (`MSG91_AUTH_KEY`, `MSG91_TEMPLATE_ID`, `MSG91_SENDER_ID`, `TWOFACTOR_API_KEY`, `FAST2SMS_API_KEY`) are not configured.
   - Sending transactional OTP SMS to `+91` numbers in India requires Telecom Regulatory Authority of India (TRAI) **DLT registration** (Principal Entity ID, 6-character Sender Header, and approved OTP Content Template). International/trial Twilio senders without India geo-permissions + DLT registration are rejected by provider or Indian carrier scrubbing, triggering the catch-all error and stranding users with no Email OTP alternative.
2. **Incomplete Indian Mobile Normalization (`normalize_indian_phone`)**:
   - `sms_service.py` stripped non-digits and one leading `91` when `len > 10`, but **did not** strip a leading `0` (`09876543210` remained 11 digits and failed), did not guard against double `+91` paste edge cases, and **did not** validate the Indian mobile prefix rule `^[6-9]\d{9}$` (allowing `0000000000` or `1234567890` to reach the SMS provider and fail).
3. **Provider Name Exposure & Dead-End Fallback**:
   - `POST /api/auth/phone-otp/send` returned `"provider": "twilio"` in client-visible error payloads (violating provider-hiding security rules) and highlighted `"Explore as Guest Farmer"` even when a real verified account was needed.
4. **Rate-Limit, Attempt & Schema Gaps**:
   - Verification cancelled after `3` attempts instead of `5`, lacked temporary per-identifier lockout + audit logging on repeated failures, and did not track SMS provider health (`sms_degraded`).
   - `users` table (`backend/app/database/models.py`) had only a single `is_verified` boolean — no separate `phone_verified_at`, `email_verified_at`, `google_sub`, or `auth_provider` columns, preventing accurate Account Security display and safe post-auth identity linking.
   - Email SMTP secrets (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, `SMTP_FROM_NAME`) were not wired to a 6-digit Email OTP flow; Supabase's built-in default email sender has strict low hourly caps (~2–4 emails/hr) unsuitable for production OTPs.

---

## 3. Environment & External Status Summary (Key Names Only — Zero Secrets Logged)

| Component | Env / Config Key Names Checked | Current Status |
|---|---|---|
| Twilio SMS | `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_PHONE_NUMBER`, `TWILIO_MESSAGING_SERVICE_SID` | Present in env names; live India delivery blocked until paid upgrade + India geo-permission + DLT registration |
| India DLT SMS (MSG91 / 2Factor / Fast2SMS) | `SMS_PROVIDER`, `MSG91_AUTH_KEY`, `MSG91_TEMPLATE_ID`, `MSG91_SENDER_ID`, `TWOFACTOR_API_KEY`, `FAST2SMS_API_KEY` | Not set (recommended for reliable `+91` OTP delivery) |
| Custom Email SMTP | `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, `SMTP_FROM_NAME`, `SMTP_USE_TLS` | Must be set in Vercel & Supabase Auth custom SMTP (default Supabase sender is dev-only) |
| Supabase Auth | `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_JWKS_URL`, `SUPABASE_SERVICE_ROLE_KEY` | Configured; Supabase Phone provider, custom SMTP, and 6-digit `{{ .Token }}` email template must be verified in dashboard |
| Bot Protection (Optional) | `TURNSTILE_SECRET_KEY`, `VITE_TURNSTILE_SITE_KEY` | Optional; supported by server verifier after repeated failures when configured |
| Google Play Reviewer | `PLAY_REVIEWER_ENABLED`, `PLAY_REVIEWER_EMAIL`, `PLAY_REVIEWER_PHONE`, `PLAY_REVIEWER_OTP_HASH` | Scoped server-controlled reviewer hook (disabled unless explicitly configured) |

---

## 4. What Must Be Configured Outside the Code (Manual Steps)

1. **Paid Production SMS Provider**: Configure a funded production SMS account (MSG91 or 2Factor recommended for India, or upgraded Twilio with India SMS permissions enabled) in both Supabase Dashboard (`Authentication > Providers > Phone`) and backend environment variables.
2. **India DLT Registration**: Register Agro AI's Principal Entity, 6-letter Sender ID (e.g., `AGROAI`), and exact 6-digit OTP SMS template on an Indian DLT portal (Jio/Airtel/VIL/BSNL) and bind the Template ID in the SMS provider (`MSG91_TEMPLATE_ID` / Supabase Phone settings).
3. **Custom Domain SMTP + DNS Authentication**: Configure transactional SMTP (e.g., Resend, AWS SES, Postmark, or SendGrid on `agroai.live`) using `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, `SMTP_FROM_NAME`, and publish **SPF**, **DKIM**, and **DMARC** DNS records for `agroai.live`. Keep Supabase's default sender for development only.
4. **Supabase Auth Email OTP & Redirect Allow-list**: In `Supabase > Authentication > Email Templates > Magic Link / OTP`, include `{{ .Token }}` (6-digit code, 10-minute expiry = `600`s, 60-second cooldown) with the bilingual English + Kannada template, and restrict `Redirect URLs` strictly to `https://agroai.live/**`, `https://www.agroai.live/**`, and `com.agroai.kisan://auth/callback`.
5. **Play Store Reviewer Credentials**: Add a dedicated test phone/code pair in `Supabase > Authentication > Providers > Phone > Test Phone Numbers` (or set `PLAY_REVIEWER_*` secrets) for Google Play review.
6. **Kannada Copy Review**: Review the Kannada (`kn`) UI strings and bilingual Email OTP template with a native Kannada speaker before launch.
