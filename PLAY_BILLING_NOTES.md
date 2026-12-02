# Google Play Payments Policy & Billing Notes (`STEP 0`)

*Compiled from Google Play's current Payments Policy. No purchase flow will be enabled until you confirm.*

---

## 1. Product Classification for Agro AI

| Agro AI Product / Feature | Classification | Required Payment Rail in Android Play App |
| :--- | :--- | :--- |
| **Membership Plans** (Farmer Pro / Premium tiers) | **Digital subscription** | **Google Play Billing System (GPBS)** required |
| **AgroGPT Premium** (AI chat / higher quotas) | **Digital subscription / in-app feature** | **Google Play Billing System (GPBS)** required |
| **Agro AI Mart Produce** (seeds, fertilizers, physical produce) | **Physical goods** | **Standard merchant gateway (Razorpay)** — GPBS prohibited/exempt |
| **Logistics Transport Booking** (truck/tractor trips) | **Real-world physical service** | **Standard merchant gateway (Razorpay)** — GPBS prohibited/exempt |

---

## 2. Server-Side Play Billing Requirements (When Enabled)
- **Never trust client callbacks:** Entitlements must only update after server-side verification against the **Google Play Developer API** (`purchases.subscriptionsv2.get`).
- **Real-time Developer Notifications (RTDN):** Configure a Google Cloud Pub/Sub topic + push endpoint to receive and idempotently process renewals, cancellations, expirations, refunds, and grace/account-hold states.
- **Single Source of Truth:** Account and subscription status (`UserSubscription`) stays synchronized across Web and Android App.
