# Phase 0 report: governance, AI limits, app-only gates, Coming soon

Date: 8 Dec 2026 · Branch: `feature/build-now` · **Not deployed. Not pushed.**
After-screenshots: `scratch/qa/after-phase0-2026-12-08/` (kept out of git). Before-screenshots: `scratch/qa/before-2026-12-08/`.

## What was built

| # | Item | Result |
|---|---|---|
| 1 | Permissions table, Super/Mid/Staff layers, region scope | `admin_role_permissions` table overrides the code defaults; server checks (`has_permission`) read it (15 s cache, cleared on change). Admin accounts get `regions` (state/district). Only the Super Admin can change permissions, through maker-checker. Audit logs can only ever be read. |
| 2 | General maker-checker engine | `admin_pending_changes`: propose → Super Admin approves or rejects with a reason → applied now or on a scheduled date → rollback. Before/after snapshot, audit-log entry at every step, rollback refused while a newer change to the same item is live. First users: role permissions, AI limits, plan publishing, admin role changes, account suspension and reinstatement. |
| 3 | Admin accounts | Mid admins invite staff (waits in Access Requests for the Super Admin); staff cannot invite. A mid admin's role change or suspension returns "pending approval" and changes nothing until approved. Offboarding (Super Admin) disables the account and ends every session at once. The existing rule that admins cannot act before two-factor is set up is unchanged. Approvals, rollbacks and offboarding ask for a fresh authenticator code in production. |
| 4 | Website "Get the app" cards | Drone, Mart, Mart seller, Inputs compare and Satellite now show a "Get the app" card on the website. `mart.html` is a "Get the app" page. "DGCA-approved/verified" text removed from the website (English, Kannada, Hindi). The download button appears once a Play Store link is set in the admin panel. |
| 5 | Shared "Coming soon" screen (app) | One screen for Logistics, Credit Score, Satellite Twin, Carbon Credits, Crop Insurance, Soil DNA Lab, Farm Passport (and Bank Loans, which has no card yet). Optional "Notify me" with a consent tick box; stores the consent text, version and time; can be turned off. Guests are asked to sign in. |
| 6 | AI limits | Diagnosis free limit is 3 a day (migration changes 10 → 3 only where nobody edited it). Agro GPT: 30 messages a day, 10 an hour, 1,000 characters, 30 guest messages an hour per network. These are **starting values for you to confirm** in the admin panel. Spend guardrail: estimated cost per call × calls, daily and monthly budget, owner alert at 80 %, AI pauses at 100 % with an honest message. **Costs and budgets are 0 (off) until you set them**; nothing is guessed. |
| 7 | Plans | Non-Super admins can "Submit for Super Admin approval" on a draft version; it appears in Approvals with rollback. Payments stay off. No plan names or prices were added. |
| 8 | Admin panel | New "Approvals & Governance" page: approval queue with before/after table, approve with authenticator code, reject with reason, roll back, scheduled date; AI limits and estimated spend; owner alerts; role permission grid; invite staff; offboard. |

## Checks

| Check | Result |
|---|---|
| Backend tests (full suite, repo root) | PASS: 521 passed |
| New Phase 0 tests (`backend/tests/test_governance_phase0.py`, 19 tests) | PASS |
| Python 3.12 grammar parse of every backend file | PASS |
| App typecheck (`tsc`) and production build | PASS |
| Admin typecheck (`tsc`) and production build | PASS |
| Website gates (Drone, Mart, Mart seller, Inputs, Satellite) in a browser | PASS (screenshots) |
| App More screen unchanged except Soon cards now open the Coming-soon screen | PASS (screenshot) |
| Coming-soon "Notify me" as guest shows the sign-in message | PASS (screenshot) |
| PostgreSQL migration `governance_v1` on a real Postgres | NOT TESTED (runs at startup on deploy; written in the same pattern as the farmer app migration) |
| Admin Governance page in a browser with a logged-in admin | NOT TESTED (needs a real admin login with two-factor) |
| Step-up code on approve in production | Tested with the flag on (wrong code → refused); NOT TESTED with a real authenticator |

Existing tests updated because behaviour changed as specified: diagnosis limit 10 → 3 (3 files), a mid admin's role change now returns "pending approval" and is approved by the Super Admin, the Super Admin now has 11 modules (added AI limits and Governance).

## Things you should know

1. **Web Mart is now app-only.** `mart.html` previously ran the full web Mart (browse, cart, orders, seller sign-up). It now shows a "Get the app" card. The Mart code is still in `js/mart/` and can be switched back.
2. **Plan Manager is not in the admin menu** (this was already the case before Phase 0). The new submit button works, but you can't reach the page until it is added to the menu. Shall I add it?
3. The website Schemes page has a "My Land & FRUITS" tab. It is about scheme eligibility, not satellite monitoring, so I left it.
4. The website diagnosis texts now say 3 a day. The app already reads the limit from the server.
5. A mid admin can no longer undo a Super Admin's ban directly; reinstatement goes to Approvals.
6. Local website testing uses a stale generated `public/` folder; the deploy build regenerates it. I did not regenerate it.

## Decisions needed from you
- Confirm or change the Agro GPT starting limits (30/day, 10/hour, 1,000 characters, 30 guest messages/hour per network).
- Set the estimated cost per Agro GPT answer and per diagnosis and the daily/monthly budget, if you want the spend cap on.
- Add a "Bank Loans" card to the More screen? (The Coming-soon screen supports it; I didn't add the card without your OK.)
- Approve Phase 0 so I can start Phase 1 (logistics core). Phase 1 still needs answers to questions 3–6 in `BUILD_INSPECTION.md`.
