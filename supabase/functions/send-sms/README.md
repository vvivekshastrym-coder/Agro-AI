# send-sms hook

Supabase Auth creates and verifies phone codes. This function delivers them through MSG91 SMS.
WhatsApp delivery is not implemented yet.

## Secrets (Supabase only, never in web or app code)

- `SEND_SMS_HOOK_SECRET` (shown when you create the hook, format `v1,whsec_...`)
- `MSG91_AUTH_KEY`
- `MSG91_TEMPLATE_ID` (DLT-approved OTP template)
- `MSG91_SENDER_ID`

## Switch on, in this order

1. `supabase functions deploy send-sms --no-verify-jwt` (requests are authenticated by the hook signature)
2. `supabase secrets set ...` for the secrets above
3. Supabase dashboard: enable Phone sign-in with a 6-digit code and 300 second expiry,
   then Authentication > Hooks > Send SMS > this function's URL
4. Backend (Vercel): `SUPABASE_AUTH_SMS_ENABLED=true`, `SMS_PROVIDER=supabase`, `SUPABASE_ANON_KEY`
5. Do not set `MSG91_WIDGET_ID` / `MSG91_WIDGET_TOKEN`: the widget is a second OTP system

To switch back, remove `SMS_PROVIDER` and `SUPABASE_AUTH_SMS_ENABLED` and redeploy.

## Test

    node --test supabase/functions/send-sms/handler.test.mjs
