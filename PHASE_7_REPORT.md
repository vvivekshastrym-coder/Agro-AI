# File 28, Phase 7: full test (app and admin panel), 26 Dec 2026

## NOT WORKING
- One backend test fails: the app sign-in screen does not contain the OTP wording the test expects (failing since Phase 0, left alone).
- Lint is not clean. ESLint: mostly formatting (26,240), 347 `any` types, 26 React hook dependency warnings, 5 empty blocks. Python: unused imports and redefinitions only; no undefined names remain.
- Known dependency warnings: python-jose, pillow, ecdsa (pip-audit); 2 moderate in root runtime packages; app build tool (vite, developer machine only) needs a major upgrade; root developer packages 27.
- Open product gaps from Phase 6: SOS messages nobody; no handover after a breakdown with load; booking-fee refund is by hand when no driver is found.
- Phase 7 gate NOT passed: Files 19, 11, 17 and the all-in-one check are not available, and many features are still NOT TESTED.

## FIXED (on branch release/file28 only, not live)
- Payment verification held a database lock while waiting for Cashfree. This matches the production statement timeout on 23 Dec (likely cause, not reproduced on Postgres).
- Crop diagnosis never saved the full result (missing import, error swallowed). A retry returned less than the first answer.
- Live government Mandi price fetch would crash once the data key is set (missing import).
- Admin build tools: critical vite warning cleared (`npm audit`: 0).

Each of the three code fixes has a test that failed without it.

## NOT TESTED
| Item | Reason | Your action |
|---|---|---|
| OTP sign-in | DLT pending | Finish DLT registration |
| Files 19, 11, 17, all-in-one check | Files not available | Paste them |
| Anything on a real phone | Needs your phone | Script below |
| Real payments and refunds | Real money; you make them | Script below |
| Load on booking and order paths | No Postgres here; production must not be loaded | Allow a preview database with its own password |
| Database advisors (RLS, indexes) on production | That Supabase account is not connected to me | Connect it, or run Advisors in the dashboard and send the result |
| Database backup and restore | Password in local .env is rejected | Update it |
| Maps and live location | Maps key expired (Phase 1) | Renew the key |
| Mandi price fetch against data.gov.in | No key used in testing | Set the key when you have it |

## Results
| Check | Result |
|---|---|
| Backend tests | 743 PASS, 1 FAIL (above) |
| JavaScript tests | 2 PASS |
| Type check, app and admin | PASS |
| Admin build | PASS |
| Android release APK (Phase 6; app code unchanged since) | PASS: arm64 18.3 MB, armv7 15.6, x86_64 19.6. Debug-signed, not for Play |
| Admin routes refuse anonymous and farmer (Phase 2) | PASS |
| Runtime npm packages, app and admin | 0 known warnings |
| Preview database advisors | No meaning: that database has no tables |
| Edge Functions logs | Not applicable: the project uses none |
| Sentry | No project exists, so no error alerts |
| Production errors, last 7 days (read-only) | Two groups below |

Production errors:
1. "Cashfree payment lookup failed", 21 times in one run on 24 Dec 06:30 IST. A later change that day skips orders from the other payment mode. Not seen since.
2. Statement timeout on the payment order lock, once on 23 Dec. See FIXED; not live.

The Vercel team is on the Pro plan, so the 2 and 10 minute scheduled jobs are allowed (open question from earlier phases).

## Phone tests (we run these together)
Use your own account and real approved users. The new server behaviour is not live, so items marked * need your approval to deploy first.
1. Install the APK, sign in with Google, close and reopen: still signed in.
2. Switch Kannada/English on Home, Mandi, Transport, Mart, Plans, Profile.
3. Diagnose one real leaf photo; open it again from history.*
4. Ask AgroGPT one question; try voice.
5. Turn off the internet: Mandi shows last prices with an old label.
6. Transport: book with a real approved driver; accept, pickup code, delivery, cancel once; check Call 112* and the booking phone button*.
7. Mart (if you switch ordering on): one cash order with a real seller; "Delivery failed" in admin.*
8. One small real payment for a plan, then a refund approved by you; history shows both.
9. Admin panel: approve one real application as Super Admin; confirm an Admin account cannot.
10. Delete account: only with an account you truly want gone.

## Decisions for you
- May I publish the fixes (deploy)? Nothing has been deployed.
- Add error alerts (Sentry or Vercel) before launch?

## Your manual steps
Paste the four files, update the database password, connect or export the Supabase advisors, renew the Maps key.

No fake data or test accounts were created on any live system. Automated tests use throwaway local databases.
