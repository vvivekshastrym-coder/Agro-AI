# File 22 test report (honest: PASS / FAIL / NOT TESTED)

Run: backend suite on branch `feature/subscription-plans`, SQLite test DB, Cashfree never contacted (no live or sandbox calls).
Result: **675 passed, 3 failed** (of 678, ignoring two modules that cannot import `backend.*` and fail the same on `main`).
- 2 failures are the clean worktree lacking files from the working copy (`dist/sitemap.xml`, edited `Onboarding.tsx` text). Not File 22.
- 1 failure was the old cancel test; updated to the new rule (cancel keeps the plan to its end date). Now passes.
- The retired monthly-quota test was removed on purpose (replaced by the new engine tests).

| Area | Result | How |
|---|---|---|
| Upgrade credit rule (whole rupees, round down, never free) | PASS | unit |
| New / renewal / upgrade / downgrade classification, renewal from current end | PASS | DB |
| Activation idempotent (webhook + verify), sandbox marked, ledger row | PASS | DB |
| Upgrade supersedes old plan | PASS | DB |
| Server-side limits, 402 with reset date + upgrade link, retry costs nothing | PASS | DB |
| Credit returned on AI failure, only once | PASS | DB |
| Feature disabled -> 403; switch OFF -> Free engines; Free user -> no paid credit | PASS | DB |
| Expiry back to Free; reminders once each; cancel runs to end date | PASS | DB |
| Refund blocked after credits used | PASS | DB |
| Hidden plan not listed, not purchasable | PASS | HTTP |
| Free plan endpoint reads admin-controlled limits | PASS | HTTP |
| Dashboard excludes sandbox | PASS | direct call |
| Cashfree signature/webhook handling (existing) | PASS | earlier suite |
| Concurrent credit race (parallel threads) | NOT TESTED | SQLite is not Postgres; atomic counter reused from existing tested engine |
| Postgres migration, RLS, ledger trigger | NOT TESTED | never run; **backup first** |
| Pending-payment re-check job against Cashfree | NOT TESTED | no gateway call made |
| Cashfree refund API call end to end | NOT TESTED | needs sandbox order |
| Admin approve/refund routes over HTTP with roles | NOT TESTED | only imported and mounted |
| Cron on Vercel (daily only) | NOT TESTED | |
| Real checkout (Redirect/modal) | NOT TESTED | frontend not built |

## NOT built (do not promise)
Plans/Buy page and credits display in website and app, admin screens (Plan Manager approvals, subscribers, refunds, dashboard UI),
extra-diagnoses add-on, GST setting and receipts, one Free tier per phone, WhatsApp/SMS reminder delivery (reminders are recorded and shown, not sent),
Kannada review by a native speaker, in-app purchase. Crop profiles / severity / organic guidance are not gated, so they are not listed as plan benefits.

## Added with the Plans page and admin screens
| Item | Result |
|---|---|
| Admin app type-check (`tsc --noEmit`) with the new Subscriptions page and Plan Manager changes | PASS |
| Plans page script syntax (`node --check js/pages/plans.js`) | PASS |
| Backend subscription + quota tests (32) | PASS |
| Plans page in a real browser at 320/360/390 px, Kannada and English, offline display | NOT TESTED |
| Sandbox checkout end to end (Buy, redirect, return, verify) | NOT TESTED (needs published plans and sandbox keys) |
| Admin screens clicked through in a browser | NOT TESTED |
| Plan display inside the Android/Flutter app | NOT BUILT (the website page also works in the app's web view; Buy is hidden there) |
