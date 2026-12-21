# File 20: Live Mandi Prices - Test Report

Branch: `feature/mandi-live-prices`. Nothing is deployed. No production switch was changed.
Rule used: tests use real accounts only. No market, commodity or price was seeded. No fake PDF or fake price row was made.
Test data in the automated tests is created under names starting "F20 " and deleted at the end of the run.

Result words: **PASS** = checked by an automated test or a direct check. **FAIL** = checked and wrong. **NOT TESTED** = could not be checked here, with the reason.

## Automated run
- Mandi tests (`test_file20_mandi_live.py`, `test_phase2_mandi_content.py`, `test_mandi_manual_management.py`): 64 passed.
- Full backend suite: 663 passed, 1 failed. The failure is `test_otp_verification_and_linking.py::test_open_redirect_protection_and_frontend_bilingual_ui_contract`. It checks login-screen text changed by earlier, unrelated work and is not part of Mandi. `test_crop_disease_intelligence_engine.py` cannot be collected (existing import error, unrelated) and was left out.
- Admin app: type check passes. Farmer app: type check passes. Website script: syntax check passes.

## Who can do what (server-enforced)
| Item | Result | Note |
|---|---|---|
| Super Admin, Admin, staff can save prices and they are live at once | PASS | farmer read confirms it |
| Farmer and signed-out person cannot write or open admin screens | PASS | admin API answers 401/403/404 (hidden by design) |
| Role sent from the screen is never trusted | PASS | role comes from the signed-in account on the server |
| Staff limited to chosen districts/markets cannot write elsewhere | PASS | |
| Only Super Admin can add/rename markets and commodities, set staff limits, restore versions, delete entries | PASS | |
| Staff and Admin can only request a new commodity; Super Admin decides | PASS | |
| Another staff member can correct a wrong price | PASS | each save adds a numbered version |
| Staff cannot see history of prices they never touched | PASS | |
| PDF upload is Admin and Super Admin only | PASS | staff and farmer refused |
| Every write is in the audit log | PASS | |
| Database-level (Postgres RLS) enforcement of the above | NOT TESTED | Postgres is not reachable here. The new table has RLS on and anon revoked in the migration, but it has never run on Postgres. Access in this project goes through the FastAPI server, which is where the rules are enforced. |

## Saving prices
| Item | Result | Note |
|---|---|---|
| Bad numbers (zero, negative, min above modal, text) rejected, nothing saved | PASS | |
| Unknown market, commodity, unit, future date rejected | PASS | |
| One bad row does not block good rows; duplicates flagged | PASS | |
| Big change from last price needs confirmation, then saves | PASS | default limit 30%, Super Admin can change |
| Old date warning | PASS | |
| Dry run saves nothing | PASS | |
| Bulk CSV: errors per line, publish at once, flagged rows wait for confirmation | PASS | |
| Version history and restore (Super Admin only) | PASS | |
| Delete wrong entry keeps its history | PASS | |
| Copy previous prices fills the grid only, never publishes | PASS | |
| Status board and stale-market list | PASS | |
| Enter-key navigation and layout of the quick entry grid on a phone or laptop | NOT TESTED | no browser here |

## PDF upload
| Item | Result | Note |
|---|---|---|
| Refuses a non-PDF, a file over 10 MB, a PDF over 20 pages | PASS | |
| Refuses a picture-only PDF with a clear message | PASS | tested with a blank page |
| Daily limit (10 per person) | PASS | counted in server memory, so it can reset on a serverless restart |
| Saves and publishes nothing; PDF not stored | PASS | row count unchanged after preview |
| Only existing crops are matched; unknown lines ignored; instructions inside the text have no effect | PASS | logic test with plain text lines, not a real sheet |
| Reading accuracy on real rate sheets | NOT TESTED | no real sample PDFs were given. Do not rely on PDF reading until real samples are tried. |
| Reading scanned PDFs (OCR/AI) | NOT TESTED | not built. No OCR/AI key is set up; if added later it must live in server secrets only. |

## Farmer side
| Item | Result | Note |
|---|---|---|
| Public catalogue, prices and change-token endpoints | PASS | |
| Crop with no price returned as "not updated" (no guessed price) | PASS | |
| "Old price" flag after 2 days (Super Admin can change) | PASS | |
| Trend and chart only with 2 or more real days in the same unit | PASS | |
| Withdrawn or restored price changes what farmers see | PASS | |
| Public read limits (separate looser limit for the change check) | PASS | |
| State/district/market pickers, Kannada and English search, category filter on screen | NOT TESTED | code written and type-checked; never opened in a browser |
| "Updated X ago", "Old price", "Not updated yet", note text display | NOT TESTED | same reason |
| Live update without reload (30 s change check) | NOT TESTED | timing not measured. By design a saved price shows within about 30 s plus up to 10 s server cache. |
| Offline: last loaded prices with an "Offline" label | NOT TESTED | not tried in a browser or phone |
| No clipped text at 320 px; Kannada text fits | NOT TESTED | no browser here |
| App stays under the 60 MB limit | NOT TESTED | no APK built. The change is small text and code only. |
| Website Mandi view uses the same live data | NOT TESTED | script syntax-checked only |

## Database migration
| Item | Result | Note |
|---|---|---|
| Backup taken before the change | PASS | local SQLite copy, integrity ok, git-ignored |
| Migration on a fresh SQLite copy | PASS | |
| Migration is additive and safe to run twice | PASS | on SQLite |
| Migration on Postgres | NOT TESTED | Postgres not reachable. Take a Supabase or pg_dump backup first. |

## Needs real data before launch (not invented)
- Pilot district and APMC markets, and who enters prices each day.
- Starting commodity list with Kannada names (Super Admin adds them in Structure).
- Real staff accounts and their district limits.
- 2-3 real PDF rate sheets to measure PDF reading.
- Native Kannada review of every Kannada text (screens and the staff guide).

## Known limits
- Two region ideas exist: the older admin `regions` field and the new Mandi staff limits. Only the new one controls Mandi.
- Live update uses a 30 s check, not Supabase Realtime, because the project runs on FastAPI.
