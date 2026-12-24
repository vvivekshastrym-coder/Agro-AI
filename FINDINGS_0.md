# Findings, Phase 0 (File 28: Android app and admin panel), 24 December 2026

The public website is out of scope.

## Stack
| Part | What it is | Where |
|---|---|---|
| Android app | React + Vite screens in a Flutter shell (`com.agroai.kisan`); a Capacitor project is also still in the repo | `agro-ai-app/`, `flutter_app/`, `android/` |
| Admin panel | React + Vite | `admin/` |
| Shared server | FastAPI on Vercel (no Supabase Edge Functions; prompt files that mention them map to FastAPI routes) | `backend/app` |
| Database | Supabase Postgres, Singapore, in an account not connected to this assistant | |

## Branches
- Live code: `origin/main` at `c864b2c`.
- Working branch: `release/file28` = the File 27 work plus the live payment fixes. Not pushed, not deployed.
- `feature/app-pay-on-website`: the app's "Pay on our website" button. Not committed, not merged.
- `feature/mart-seller`: earlier File 7 work, uncommitted and far behind.
- A Supabase project `agro-ai-preview-test` is active. Vercel preview has no database variables.

## Screens that exist (presence only, not a test result)
- App: sign-in, onboarding, diagnosis, AgroGPT, weather, Mandi, schemes, pest radar, farm profile, plans, transport booking, driver mode, Mart (buyer and seller), drone services, inputs comparison.
- Admin: users, plans, payments, subscriptions, diagnosis usage, logistics (operations, drivers, applications, maps), Mart, Mandi, content and broadcasts, knowledge and datasets, data requests, governance, audit logs, monitoring, feature switches.

## Known gaps (from the File 27 code checks)
- No rider system. No "delivery failed" step. No seller or driver-search time limits.
- SOS messages nobody. No automatic WhatsApp. No first-3-bookings discount.
- The refund rules R1 to R6 are only partly built.
- Account deletion does not erase everything.

## Secrets (names only). Entered in Vercel, Production, by the owner
| Name | State |
|---|---|
| `SMTP_PASSWORD` | Missing: own email sender is off |
| `LOGISTICS_PIN_SECRET`, `PII_FINGERPRINT_KEY`, `MART_PII_HASH_SECRET` | Missing: they fall back to `SERVER_SESSION_SECRET`. Set before real bookings or sellers exist |
| `ENFORCE_APP_ATTESTATION`, `FIREBASE_PROJECT_NUMBER`, `AGRO_MOBILE_HMAC_SECRET` | Missing: app-only checks not fully configured |
| `GOOGLE_MAPS_SERVER_KEY` | Local key reported expired; the production value cannot be read |
| `SERVER_SESSION_SECRET`, `TWILIO_AUTH_TOKEN` | Present; should be marked "Sensitive" |

Also: `DATABASE_URL` and `DIRECT_URL` in the local `.env` files are rejected (password). Android release signing values are not set up on this computer.
This list was taken earlier on 24 December and not re-read for File 28.
