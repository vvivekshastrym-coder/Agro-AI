# Environment variables

Local secret files are excluded by `.gitignore`. Never paste secret values into issue reports or audit documents.

## Backend template (`backend/.env.example`)

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | Backend database connection. |
| `REDIS_URL` | Optional Redis/cache connection. |
| `SECRET_KEY`, `ALGORITHM` | Token signing configuration; use a high-entropy secret in deployment. |
| `ACCESS_TOKEN_EXPIRE_MINUTES`, `REFRESH_TOKEN_EXPIRE_DAYS` | Token lifetimes. |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | Google OAuth integration. |
| `GEMINI_API_KEY` | Generative AI provider integration. |
| `OPENWEATHER_API_KEY` | Optional weather provider integration. |
| `CASHFREE_APP_ID`, `CASHFREE_SECRET_KEY`, `CASHFREE_ENV` (`sandbox`/`production`) | Payment integration (Cashfree). The secret key also signs webhooks. |
| `ENVIRONMENT`, `ALLOWED_ORIGINS` | Runtime mode and CORS allow-list. |
| `RECAPTCHA_SECRET_KEY` | CAPTCHA verification. |

## Mobile template (`agro-ai-app/.env.example`)

| Variable | Purpose |
| --- | --- |
| `VITE_SUPABASE_URL` | Supabase project URL. |
| `VITE_SUPABASE_ANON_KEY` | Public client key intended for browser/mobile clients; protect data with RLS and never place service-role credentials here. |

The root `.env` and `.env.local` are ignored local files. Their contents were not inspected for this audit. Provider configuration also exists in deployment settings and Supabase Edge Function secrets; verify those in their respective consoles without exporting values into source control.
