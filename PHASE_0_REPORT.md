# Phase 0 report: preflight (24 December 2026)

**Gate: NOT PASSED.** There is no database backup yet.

## NOT WORKING
- Database backup: the database password stored on this computer is rejected.
- Google Maps: the local key is reported expired.
- One backend test fails (app login screen wording).
- Dependency audit reports 1 critical and several high issues.
- Payment maintenance job logged 21 failed Cashfree lookups.

## FIXED
- Nothing in this phase. It is inspection only. (The seller order screen, built before Phase 0, is included on the working branch.)

## NOT TESTED
- Database tables, row level security, storage, restore: no database access.
- Production Maps key: the value cannot be read.
- Cause of the Cashfree lookup errors.
- Whether email codes arrive (depends on Supabase mail settings).
- GitHub Actions status: no GitHub tool on this computer.
- Release (signed) Android build and any real phone.
- Phone OTP: DLT pending.

## Done
- Inspected code, branches, Vercel project, production variable names and logs. Details in `FINDINGS_0.md`.
- Live site is healthy; no 402 block.
- Created the working branch `release/file27`.
- Built the app, admin panel, website and an Android debug app. Ran 699 backend tests.

## Gate
| Requirement | State |
|---|---|
| Backup verified | NOT DONE |
| App, website, admin build | PASS |
| Missing secrets listed, with where to enter them | DONE (`FINDINGS_0.md`) |

## Your steps
1. **Database password.** In Vercel or Supabase, find the current connection string and put it in `DATABASE_URL` and `DIRECT_URL` in `Agro AI/.env`. **Do not press "Reset password"**: the live site would stop until Vercel is updated. Do not send it in chat.
2. Also download or confirm a backup in the Supabase dashboard (Database, Backups), and tell me the plan shows one.
3. New Maps key: both local `.env` files and Vercel.

## Decisions for you
- May I take the backup to `C:\Users\vivek\AgroAI-backups\`? It contains farmers' personal data, stays on this computer and is not put in the repository or any cloud.
- Should I commit the uncommitted work in `Agro AI` and `feature/mart-seller` to safety branches? Today it exists only on this computer.
- The earlier questions still open: the missing prompt files (5 to 21, 23 to 26), which real accounts to use, who else may approve production changes, and the refund values.
