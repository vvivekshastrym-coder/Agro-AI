# Play Billing findings (File 22)

Status: **findings only. In-app purchase is NOT built and NOT enabled.** The in-app Buy button stays OFF until the owner decides.

## What the rules say (checked 2026-12, partly unverified)
- Plan memberships and AgroGPT/diagnosis credits are **digital goods**. For an app distributed on Google Play, the default rule is
  that digital subscriptions sold inside the app use **Google Play Billing**. Mart goods and transport bookings are physical, so they keep Cashfree.
- India: Google applies "user choice billing" (an alternative payment system offered next to Play Billing, with a 4% lower service fee)
  since April 2023, following the CCI order. Sources: [Google Play Console Help](https://support.google.com/googleplay/android-developer/answer/13306652),
  [Google India blog](https://blog.google/intl/en-in/products/platforms/sustaining-google-play-as-a-valuable-partner-to-indias-app-ecosystem/).
- **NOT verified:** whether India's arrangement changed in 2026. A 2026 search only showed Australia, Japan and EEA dates. Read the live
  policy page, or ask Play Console support, before launch.

## What the build does today (safe by default)
- The website sells plans through Cashfree. The app **shows** the plan, credits and renewal date from the server (`GET /api/plans/me`),
  so one account and one plan work on both.
- **No website payment link, price nudge or "pay on the web" text is added inside the app.** That could breach the anti-steering rule.
- A "reader app" style note ("manage your plan at agroai.live") is also NOT added; it needs policy confirmation first.

## Choices for the owner (stop point)
1. **Play Billing only in the app** (safest; Play's fee applies; needs RTDN + `purchases.subscriptionsv2` server verification; reuse the same `UserSubscription`/ledger).
2. **User choice billing** (Play Billing plus Cashfree in the app; needs Google's alternative billing API and transaction reporting).
3. **App is free-use plus website purchase** (needs a policy-compliant external-offer programme; unconfirmed for India).

Nothing for any of these is enabled. The server already has the single source of truth (`user_subscriptions`) a Play purchase would write into.
