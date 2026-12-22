# File 23 – Plans screens: design notes

Owner decisions: "Most popular" = Pro (shown only when the flag is set in admin and published); prices are **plus GST**; the website menu link stays **hidden** until Cashfree approves payments (the page works at `/plans`; no menu entry was added). No deploy was done.
All Kannada text is a **DRAFT for native review**. No prices, limits or plan names are hardcoded: they come from `GET /api/plans`, `/api/plans/free`, `/api/plans/me`, `/api/payments/history`.

## Website `js/pages/plans.js` (view `plans`)
| Screen | Data read | States covered |
|---|---|---|
| Plans page: heading, tagline, Free + paid cards (stack on mobile, grid on desktop), Most popular badge, Your plan badge | plans[].versions[0]: name, name_kn, description(_kn), price_minor, is_popular, entitlements; free.limits | loading, empty ("Plans coming soon"), error + Retry, offline (last known), signed out, Free, paid, expired (shows Free) |
| Comparison table: diagnoses per day, AgroGPT (Limited / Full access) | entitlements.diagnose_leaf / kisan_chat | empty hides it |
| FAQ (5 questions), trust strip, Terms link | static text | all |
| Checkout summary (before redirect) | selected version; "plus GST"; renewal line; Terms link; "Pay securely" -> Cashfree hosted page | signed-out -> asks sign-in first |
| Payment status | `POST /payments/verify-payment` (server confirmed) + `/payments/history` | success, pending (do not pay again, Check again), failed (Retry) |
| My subscription: plan, valid until, diagnoses/AgroGPT left, reset time, payment history, cancel renewal | /plans/me, /payments/history | Pro hides the AgroGPT count (full access) |

## App `agro-ai-app/src/pages/Plans.tsx` (route `/plans`, linked from More)
Plan + credits, all-plans cards with Most popular badge, stop renewal, offline "last known" label, Retry. **No Buy button and no link to the website** (in-app purchase OFF until the Google Play decision).

## Admin `admin/src/pages/PlanManager.tsx`
New "Most popular" checkbox (`is_popular`; goes live only through the existing Super Admin approve-and-publish flow). Backend: `subscription_plan_versions.is_popular` (added to migration `subscription_v1`).

## NOT BUILT / NOT CHECKED (honest list)
- NOT BUILT: refund policy page and real refund FAQ text (File 18 is not done; the FAQ says so honestly). Receipts in payment history. Crop profiles / history / voice / alerts rows (those features are not live, so they are not shown).
- NOT BUILT: usage chip on Diagnose/AgroGPT, "limit reached" bottom sheet, payment-status screen in the app (needs the in-app Buy switch), Upgrade/Renew buttons in the app, admin live card preview, diff/version-history UI beyond what exists.
- NOT CHECKED: screenshots at 320/360/390/desktop in Kannada and English (no browser available here), real Cashfree sandbox checkout, screen-reader testing, large-text mode.
