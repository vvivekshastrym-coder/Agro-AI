# Conflicts between File 27 and the current code

| # | File 27 says | Code on `main` does | To be resolved in |
|---|---|---|---|
| 1 | Only the Super Admin approves refunds (R1.2) | Mart refunds and manual refunds can be issued by Admin as well as Super Admin (`admin_mart_v1_orders.py`, `require_money`) | Phase 5 (File 27 wins) |
| 2 | Keys go in Supabase secrets or Vercel settings the owner enters | A Maps key was pasted into chat on 24 December and saved to the two local `.env` files. It is reported expired | Owner: create a new key |
| 3 | Assumes Edge Functions | The server is FastAPI on Vercel | Read as FastAPI routes |

## Approval rule (your decision, 24 December 2026)
File 27 says only the Super Admin approves. You narrowed this: only **money** approvals are Super Admin only; other approvals stay as they are.

Super Admin only: seller payout approve and release, mart refund approve and reject, subscription refund approve and reject, payout account check, logistics over-distance booking fee, marking refunds recorded on subscriptions and logistics.
Unchanged daily work: holding a payout, recording a fee or manual refund already paid, requesting a refund, non-money approvals.
Payment assist-activate was already blocked for everyone.
