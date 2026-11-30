# Agro AI cleanup and production readiness report

Date: 2026-11-30

## Scope and safety

Audit performed on branch `security/hardening`. The working tree already had extensive user changes before this work, including logistics dual-portal source, tests and migration; admin source and generated assets; mirrored page updates; sitemap edits; and backend auth/admin/logistics changes. These were preserved. No source files were deleted or moved, no package versions were changed, and no deployment or credential rotation was performed. Ignored local databases, environment files, uploads, exports and release artifacts were retained.

## Inventory

- Static public website: root HTML, `js/`, `css/`, `fonts/`, `icons/`; deployable copies under `public/`.
- FastAPI backend: `backend/app/` with auth, database, routers and services; `api/index.py` is the Vercel adapter.
- Admin React app: `admin/`; prebuilt deployment assets under `public/admin/`.
- Capacitor client: `agro-ai-app/` plus native `android/` and `ios/` projects.
- Data/platform: root `supabase/` migrations, mobile Supabase functions/migrations, root schema SQL and backend migration helpers.
- Supporting code: `scripts/`, `backend/evals/`, `backend/tests/`, `docs/`, deployment manifests.

## Changes made

- Added repository entry documentation and focused architecture, setup, environment, API, database, deployment, and cleanup notes.
- No files removed, moved, or dependencies removed/updated. No uncertain assets were quarantined because no safe deletion candidate was established.
- Duplicate root and `public/` web files are documented as deploy/publishing mirrors. Separate package and migration roots correspond to separate apps/deployment targets.

## Validation results

- `npm run build`: passed.
- `npm --prefix admin run build`: passed; Vite warns that `/admin/fonts/fonts.css` is not present at build-time resolution and reports a 778.46 kB minified JS chunk. The font source exists at `admin/public/fonts/fonts.css`; validate its deployment URL and consider code splitting.
- `npm --prefix agro-ai-app run build`: passed; Vite reports a 580.51 kB minified JS chunk.
- `pytest -q backend/tests` from root: collection failed for two tests with `ModuleNotFoundError: backend`.
- `PYTHONPATH=. python -m pytest -q backend/tests`: **298 passed** in 92.50 seconds (1,455 deprecation warnings).
- `python -m compileall -q backend api`: passed.
- `npm audit --omit=dev --audit-level=high` (root): reported 22 vulnerabilities (9 high, 12 moderate, 1 low).
- Admin audit: one moderate Vite advisory.
- Mobile audit: 10 advisories (6 high, 4 moderate). Some suggested fixes require breaking major upgrades; none were applied.
- Root report includes high-severity transitive findings involving Firebase's gRPC dependency chain, the MCP SDK, and Zod, plus moderate findings in Hono, `qs`, `seroval`, `uuid`, and other transitive packages. Mobile findings include Firebase transitive dependencies and React Router; admin flags Vite. Confirm exact patched versions against each lockfile before updating.
- The builds regenerated ignored build outputs and the tracked mobile `tsconfig.tsbuildinfo`; because that file was already user-modified, it was preserved.

## Security findings and limitations

- `.env`, `.env.local`, `backend/.env`, and `agro-ai-app/.env` are ignored and untracked. Their values were not read or included in this report. Example templates use placeholders.
- Dependency advisories above require compatibility review and prioritized upgrades.
- No automated secret scanner (`gitleaks`/equivalent) or Python dependency auditor (`pip-audit`) was available in the environment; this is not a proof that all secrets or vulnerabilities are absent.
- `vercel.json` sets a CSP containing `unsafe-inline` and `unsafe-eval`; assess whether these can be narrowed after observing current scripts and deployed behavior.
- The project has multiple Python dependency manifests with overlapping but different dependency/version declarations; consolidate only after comparing deployment targets.

## Performance and readiness

- Both React app builds exceed Vite's 500 kB chunk threshold. Profile routes and dependencies, then split heavy screens/libraries and remeasure before claiming a performance gain.
- No performance change was made because source-level benefit could not be safely measured without profiling and feature-flow validation.
- Builds and the backend suite are successful, but end-to-end external integration checks remain pending. Treat production readiness as **not yet verified** until those checks and the dependency/security follow-up are complete.

## Remaining follow-up

1. Resolve advisories by checking compatible patched versions and updating each app's manifest/lockfile as a focused change.
2. Validate the admin font URL and split heavy bundles based on route-level profiling.
3. Run authenticated smoke checks for diagnosis, AgroGPT, mandi/weather, logistics approvals, admin roles, and daily quotas against an isolated staging environment.
4. Reconcile Python manifests and verify production environment values in their secret managers.
