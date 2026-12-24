# Go-live checklist

Status on 24 Dec 2026. Nothing here is approved until you approve it, one step at a time.
Done = seen by me. To do = needs work. You = only you can check or do it.

| # | Item | Status | Note |
|---|------|--------|------|
| 1 | Secrets in Vercel | Done (names only) | Cashfree, database, sign-in, mail, maps and cron names are set. Values not read. |
| 2 | Cashfree production keys and mode | You | Mode is production. Confirm the keys in the Cashfree dashboard. |
| 3 | Webhook URL | You | Saved with a full stop at the end. It works now; remove the full stop anyway. |
| 4 | Whitelisted site, payment methods, settlement bank | You | Cashfree dashboard. |
| 5 | Rs 1 real test paid by you | You | Also confirm the 1pm payment attempt on 24 Dec in Cashfree. |
| 6 | Terms, privacy, cookies, Mart policy, delete-account pages | Done (pages exist) | Wording not reviewed by a lawyer. |
| 7 | Refund policy page | To do | Missing. Needs your wording. |
| 8 | Database backup and restore test | You | You reported a backup. No restore test done. |
| 9 | Database changes 0029 and 0030 | To do | Run after a backup and before releasing the branch. |
| 10 | Release the branch | To do | 30+ commits are not live. Includes a sign-in security fix. |
| 11 | Monitoring and alerts | To do | Only Vercel logs and admin panel alerts. No error tracking or messaging. |
| 12 | Rollback plan | Draft | Vercel: promote the previous deployment. Database changes are not undone by this. |
| 13 | Support contact and hours | You | Confirm that the contact page is correct. |
| 14 | Staff trained | You | |
| 15 | Android signing key | You | The app now reads KEYSTORE_FILE, KEYSTORE_PASSWORD, KEY_ALIAS, KEY_PASSWORD. Use the same key as any earlier upload. |
| 20 | Android Play bundle build | To do | Signs correctly, but ends with 'failed to strip debug symbols' on this computer. |
| 16 | Android target version and size | Done | Target 36; 18 MB. |
| 17 | Play Console: data safety, account deletion, test track | You | Account deletion is still incomplete in the product. |
| 18 | Google Maps key | To do | Reported expired. |
| 19 | SMS sign-in | You | DLT registration pending. |
