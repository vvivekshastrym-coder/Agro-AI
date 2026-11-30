# Development setup

## Prerequisites

- Node.js and npm compatible with the checked-in lockfiles.
- Python 3.11 or newer for the backend.
- A PostgreSQL/Supabase project for production-like backend operation; the backend also supports an isolated SQLite test database.
- Android Studio and/or Xcode only for native Capacitor work.

## Install and run

1. Install the root frontend dependencies with `npm ci`.
2. Install the backend dependencies with `python -m pip install -r backend/requirements.txt`.
3. Copy `backend/.env.example` to `backend/.env` and set only the provider values needed locally. Never commit the populated file.
4. Run the backend from the repository root: `uvicorn backend.app.main:app --reload`.
5. Run the static site with `npm run dev`.
6. For the admin console, run `npm --prefix admin ci` and `npm --prefix admin run dev`.
7. For mobile, run `npm --prefix agro-ai-app ci` and `npm --prefix agro-ai-app run dev`.

## Validation commands

- Web build: `npm run build`
- Admin build: `npm --prefix admin run build`
- Mobile build: `npm --prefix agro-ai-app run build`
- Backend tests: `PYTHONPATH=. python -m pytest -q backend/tests`
- Python syntax check: `python -m compileall -q backend api`

The test configuration creates an isolated temporary SQLite database. Do not point test runs at a production database.
