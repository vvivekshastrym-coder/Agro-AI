# Deployment

## Vercel

`vercel.json` defines the static/API rewrites, security headers, admin no-cache policy, and the Python function entry point `api/index.py`. Its build command is `node scripts/prepare-mobile-dist.mjs`. Review the exact outputs of that script and `public/` before deployment.

## Container

`Dockerfile` installs `backend/requirements.txt`, copies backend and static assets, then starts `backend.app.main:app` with Uvicorn. Configure `PORT` and backend environment values in the runtime platform; do not bake secrets into the image.

## Firebase / native apps

`firebase.json`, `capacitor.config.ts`, `android/`, and `ios/` are platform configuration and source. Use `npm run mobile:build` and the Capacitor sync/open scripts for local native work. Signing credentials and release outputs are ignored/local and must remain outside source control.

No deployment was performed during this audit. Before a release, verify migrations and RLS, provider secrets, production build outputs, authentication boundaries, quotas, and the release channel using the target platform's checks.
