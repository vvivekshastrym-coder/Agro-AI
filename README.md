# Agro AI

Agro AI is a multi-client agricultural services product. The repository contains a static web experience, a FastAPI service, a React admin console, a Capacitor mobile application, Supabase functions and migrations, and deployment tooling.

## Repository map

- `index.html`, other root HTML files, `css/`, `js/`, `icons/`, and `fonts/`: canonical static website source.
- `public/`: Vercel/static deployment copy of the website and admin assets. Keep it synchronized through the existing publishing/build scripts.
- `backend/app/`: FastAPI application, routers, auth, database models, and services.
- `backend/tests/`: Python API and service tests; run from the repository root with `PYTHONPATH=.`.
- `admin/`: standalone Vite/React admin console; its published output is mirrored under `public/admin/`.
- `agro-ai-app/`, `android/`, `ios/`: Vite/React mobile client and Capacitor native projects.
- `supabase/`: production database migrations; `agro-ai-app/supabase/` contains mobile project functions and its separate migration history.
- `api/`, `vercel.json`, `Dockerfile`, `Procfile`, and `firebase.json`: hosting and deployment entry points.
- `backend/evals/`: diagnosis and AgroGPT evaluation/training utilities. Dataset manifests and model inputs are not disposable build artifacts.

See [Architecture](docs/ARCHITECTURE.md), [Setup](docs/SETUP.md), [environment variables](docs/ENVIRONMENT_VARIABLES.md), [API notes](docs/API_DOCUMENTATION.md), [database notes](docs/DATABASE_SCHEMA.md), [deployment](docs/DEPLOYMENT.md), and the [cleanup report](docs/CLEANUP_REPORT.md).

## Local development

- Static site tooling: `npm ci`, then `npm run dev` or `npm run build`.
- Admin console: `npm --prefix admin ci`, then `npm --prefix admin run dev` or `npm --prefix admin run build`.
- Mobile client: `npm --prefix agro-ai-app ci`, then `npm --prefix agro-ai-app run dev` or `npm --prefix agro-ai-app run build`.
- Backend: install `backend/requirements.txt`, configure the backend environment, then run `uvicorn backend.app.main:app --reload` from the repository root.
- Backend tests: `PYTHONPATH=. python -m pytest -q backend/tests`.

Do not commit local `.env` files, database files, uploaded documents, or generated native build outputs. Use the checked-in `.env.example` files as templates.
