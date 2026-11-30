# API documentation

The FastAPI application is assembled in `backend/app/main.py`; route implementations live in `backend/app/routers/`. The application exposes its OpenAPI schema through FastAPI and registers these route groups:

| Prefix | Domain |
| --- | --- |
| `/api/auth` | Authentication and OTP |
| `/api/diagnosis` | Leaf diagnosis and quota |
| `/api/agro-gpt` and `/api/agrogpt` | AgroGPT and compatibility alias |
| `/api/logistics` | Driver and logistics services |
| `/api/market` and `/api/markets` | Inputs marketplace and mandi prices |
| `/api/drone`, `/api/admin/drone` | Drone services and operations |
| `/api/weather` | Weather |
| `/api/agri`, `/api/satellite` | Agriculture and satellite services |
| `/api/admin` | Admin console APIs |
| `/api/plans`, `/api/payments`, `/api/mart` | Plans, payments, and commerce |
| `/api/schemes`, `/api/privacy`, `/api/contact` | Schemes, privacy, and contact |
| `/api/health`, `/health` | Health checks |

The full request and response schema is generated from the running application at `/docs` and `/openapi.json` where enabled by the deployment. This document describes registered groups, not provider availability or a guarantee that every integration is configured.
