# Phase 2 report: PARTIAL (24 December 2026)

Done **without Files 19 and 20**, against File 27's three gate points. File 20 (live mandi prices) was already built and merged into `main`. Branch `release/file27`. Nothing deployed or pushed. The live database was not touched.

## NOT WORKING
- File 27 says only the Super Admin approves. On the server, other roles can still approve (table below). Mart refunds are the exception, fixed earlier.
- One backend test fails (app login screen wording, sign-in area).

| What can be approved | Who can today, besides Super Admin |
|---|---|
| Driver and transport company applications, documents, vehicles, suspension | Admin, Supervisor |
| Mart sellers, category permissions, documents, licences | Admin, Supervisor, Seller reviewer |
| Mart products and photos | Admin, Supervisor, Listing reviewer |
| Older mart applications and listings | Admin, Seller or Listing reviewer |
| Seller payout (settlement) decisions | Admin |
| Over-cap booking fee, logistics disputes | Admin, Supervisor |
| Broadcasts, content pages, datasets, knowledge sources, Excel imports | Admin |
| Government scheme verification | Admin, Supervisor, Content manager, Staff |

## FIXED
| Fix | How it was checked |
|---|---|
| Farmers saw "vegetable" and "Vegetables" as two filters | Test |
| Built-in category filters showed in English in Kannada | Code only; not seen on screen |

## PASS (checked, nothing to change)
| Gate point | Evidence |
|---|---|
| Roles enforced on the server for mandi prices | Existing tests |
| A price typed by a staff account is live in the app and on the website | Done on screen with sample data |
| Audit log records it | Entry `manual_price_created`, role staff |
| Analyst is read-only in logistics; support can only ask a driver for more information | Read from the permission code |
| Admin cannot make anyone Admin or Super Admin, or change their own role | Read from the code |

Tests: 703 pass, 1 fails.

## NOT TESTED
- The same on the live database, including row level security.
- Real staff accounts and their district limits.
- PDF reading on real rate sheets (none provided).
- Real phone, offline view, Kannada screens.

## Decision for you
Who should approve? Choose one:
1. **Only you**, for everything in the table. Staff and Admin lose the Approve buttons; a "recommend" step would be needed so their checking is not lost.
2. **Only you for money** (payouts, booking fees); others as today.
3. **As today**, and File 27's rule is relaxed.

This also affects the unfinished seller work on `feature/mart-seller`, which already limits seller approvals to the Super Admin.

## Your steps
- Add real APMC markets, the crop list with Kannada names, and staff accounts.
- Review the new Kannada category names.
