# Architecture

## Applications and responsibilities

| Area | Location | Runtime / role |
| --- | --- | --- |
| Public web | Root HTML, `js/`, `css/`, `icons/`, `fonts/` | Static farmer-facing site; the root files are maintained alongside deployable `public/` copies. |
| Backend | `backend/app/` | FastAPI API; `main.py` assembles routers, static pages, health/configuration endpoints, and lifecycle handling. |
| Serverless API adapter | `api/index.py` | Adds repository/vendor paths and exports `backend.app.main:app` for Vercel. |
| Admin | `admin/src/` | Independent React/Vite console. Published files are mirrored at `public/admin/`. |
| Mobile | `agro-ai-app/src/` | React/Vite app wrapped by Capacitor for Android and iOS. |
| Supabase | `supabase/`, `agro-ai-app/supabase/` | Database migrations and mobile Edge Functions; there are two migration roots with separate histories. |
| Operations | `scripts/`, `backend/evals/`, root configs | Build preparation, audits, evaluation, and deployment configuration. |

## Backend boundaries

- `backend/app/routers/` exposes auth, diagnosis, AgroGPT, weather, markets, logistics, admin, commerce, schemes, privacy, and related HTTP routes.
- `backend/app/services/` contains domain and provider integrations, market data, diagnosis, retrieval, and validation logic.
- `backend/app/auth/` handles identity, feature access, privacy, password and entitlement concerns.
- `backend/app/database/` owns connections, ORM models, and schema synchronization helpers.
- `backend/tests/` exercises HTTP, authorization, quotas, integrity, and feature rules.

## Delivery flow

- Root `package.json` builds the Vite web shell and provides mobile preparation/sync commands.
- `admin/package.json` builds the admin bundle independently.
- `agro-ai-app/package.json` builds the Capacitor web payload.
- `scripts/prepare-mobile-dist.mjs` participates in the Vercel build flow; `vercel.json` maps API and static routes.
- `Dockerfile` runs the FastAPI backend as a container.

## Structure decisions

The current repository is a multi-app repository rather than a single frontend/backend tree. Root/public HTML duplication is intentional deployment mirroring, as are separate admin/mobile package manifests and database migration roots. They should only be consolidated as part of a dedicated migration that updates deployment inputs and verifies each target.

## Known maintenance points

- Keep root static pages and their `public/` counterparts synchronized.
- Keep admin source, `admin/dist/`, and `public/admin/` deployment references aligned.
- Reconcile `pyproject.toml`, root `requirements.txt`, and `backend/requirements.txt` before changing Python dependencies; they currently express overlapping but non-identical dependency sets.
- The repository contains local ignored state (env files, SQLite databases, uploads, exports, release artifacts); preserve it during cleanup.
