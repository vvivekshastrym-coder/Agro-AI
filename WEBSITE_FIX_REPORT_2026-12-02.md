# Agro AI performance and reliability report — 2026-12-02

Branch: `qa/website-audit-2026-12-02`  
Deployment: not performed; production configuration was not changed.

## Key findings

- Lighthouse’s live mobile LCP element was the privacy notice text (`#agroPrivacyBanner`), not a hero image. Its render waited on the page’s main content; the old 1.07 MB logo and blocking startup work also delayed rendering. A separate user-supplied Lighthouse report measured LCP at 18.9 s; the live run during this work measured 11.4 s, so the runs are not identical baselines.
- The local Twilio credentials belong to an active trial account. Recent read-only message status summaries showed Twilio error `21608` for unverified recipient numbers (15 cases); other recent SMS attempts also failed (8 `63015`). Application code cannot make a Twilio trial send to an unverified number.
- A shared legacy page loaded optional identity and Firebase code up front, and the GIS polling loop could continue indefinitely when the optional GIS script was absent.
- The browser site exposed a “Register as Farmer” Logistics link that led to a generic homepage instead of a working registration flow.

## Changes made

- Removed the website’s 1.5-second startup splash (native app behavior remains) and moved the privacy-consent script out of the document head so the page can render sooner. Consent remains available and blocks interaction until the visitor chooses a consent option.
- Replaced legacy 1.07 MB logo references with the existing genuine 192 px Agro AI mark (~50.7 KB), including explicit image dimensions and high priority for the homepage splash image where used. Preloaded local font files and deferred ordered vendor/core and feature scripts.
- Removed the unused Google Identity script and prevented repeated GIS polling when it is not present. Firebase remains dynamically imported when its phone-auth fallback is needed.
- Replaced the Logistics farmer registration link with the app booking notice, retaining Driver Registration and company/transport flows. Changed action-only `javascript:void` links to buttons.
- Updated Twilio `21608` handling to state the trial-account verification requirement and Guest Farmer alternative. Updated the associated test.
- Earlier in this working tree, mobile app routes were made lazy-loaded, the mobile logo asset was reduced, `useAuth` was corrected to require its provider, and shared API requests were deduplicated. These are included in the build-size measurements below.

## Lighthouse measurements

The user-provided original report (Lighthouse 13.6.0, simulated Moto G Power/slow 4G) reported: score 52, FCP 7.0 s, LCP 18.9 s, TBT 0 ms, CLS 0.16, Speed Index 7.0 s, and 3,267 KiB initial payload.

An agent-run live production baseline (Lighthouse 13.6.0, mobile simulated slow 4G, 360×800) measured: score 50, FCP 4.8 s, LCP 11.4 s, TBT 510 ms, CLS 0.001, payload 1,709 KiB, unused JavaScript 231 KiB. No post-change Lighthouse run was made against production because deployment was explicitly out of scope.

For an apples-to-apples local comparison, the source snapshot at `HEAD` and the modified source were both served with gzip and measured with the same Lighthouse 13.6.0 mobile configuration:

| Metric | Local baseline | Local after | Change |
|---|---:|---:|---:|
| Performance score | 70 | 94 | +24 points |
| FCP | 2.4 s | 2.5 s | +0.1 s |
| LCP | 8.6 s | 2.5 s | −6.1 s (~71%) |
| TBT | 80 ms | 0 ms | −80 ms |
| CLS | 0 | 0 | unchanged |
| Speed Index | 4.0 s | 2.5 s | −1.5 s |
| Transferred initial payload | 1,675 KiB | 470 KiB | −1,205 KiB (~72%) |
| Unused JavaScript estimate | 208 KiB | 123 KiB | −85 KiB |
| Render-blocking estimate | 790 ms | 220 ms | −570 ms |
| Main logo transfer | 1,067,800 bytes | 50,878 bytes | −95% |

The matched local run met the 2.5 s LCP and 0.1 CLS targets; FCP remained 2.5 s, above the 1.8 s goal. A desktop Lighthouse run before the final small homepage updates measured score 96, FCP/LCP 1.1 s, TBT 0 ms, CLS 0, but used an uncompressed local server and is not comparable to the mobile gzip run. A comparable final desktop Lighthouse run was unavailable in this environment.

## Build and interaction checks

- `npm --prefix agro-ai-app run build` (TypeScript + Vite): passed. Initial mobile app JS entry changed from 606.19 KB / 170.09 KB gzip to 454.71 KB / 132.03 KB gzip (~25% smaller).
- `node scripts/prepare-mobile-dist.mjs`: passed.
- `python -m pytest -q tests/test_real_sms_otp_auth.py tests/test_sms_provider_selection.py` from `backend/`: 16 passed.
- `npm run test:guest-session`: 2 passed. Targeted ESLint passed.
- Final Playwright smoke and network checks covered home, Diagnosis, AgroGPT, Weather, Mandi, Mart, Logistics, Driver, and Contact at 390×844 mobile and 1365×900 desktop. All returned 200, with no horizontal overflow, uncaught page errors, failed first-party requests, or non-crawlable anchors in the sampled pages. Logistics retained driver/company links and showed the app booking notice without a farmer registration link.
- The privacy notice is a modal consent choice and intercepts page controls until dismissed. The OTP form then correctly validates an empty/invalid number. No OTP was submitted; API writes, notifications, payments, and bookings were not triggered.
- `manifest.webmanifest` parses as JSON with the expected web app fields. No ARD/agent manifest file was found. `robots.txt` and sitemap are present; SEO module provides canonicals.
- `git diff --check`: passed.

## SMS action required

To enable verification for unverified numbers, the account owner must upgrade the Twilio account or configure an approved SMS provider and its required credentials/compliance settings. Those changes may involve billing and account access, so they were not made. Until then, the Guest Farmer route remains available. No SMS was sent during this work.

## Scope and remaining limits

- Changes are local and uncommitted; there was no production deployment or production write.
- Local Lighthouse results are lab measurements and do not establish post-deployment production performance. FCP still misses the stated target, and production must be measured after an authorized release.
- Full authenticated/API-backed form flows were not exercised because doing so could create real records or send messages. Rewritten Vercel routes that depend on platform routing were not fully verifiable on the local static server.
- The working tree contained pre-existing user changes across backend/auth/database, app, public pages, and generated assets. These were preserved. The report summarizes this task’s changes and notable pre-existing performance work; see `git status` for the full inventory.
