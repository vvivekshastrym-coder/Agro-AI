# Database and migrations

## Sources of schema changes

- `supabase/migrations/`: primary Supabase project migration history (`0002` through `0010` currently present).
- `agro-ai-app/supabase/migrations/`: mobile project migration history; keep its ordering separate from the root history.
- `backend/migrations/`: legacy or backend-managed SQL migration scripts.
- `backend/app/database/models.py` and adjacent database modules: SQLAlchemy models and compatibility/schema helpers.
- `supabase_schema.sql`: root schema snapshot/reference.

The database includes farmer identity/profile, feature access and usage, market/input catalog, diagnosis, privacy/consent, admin, and logistics domains. Review the migrations and ORM models together before schema changes. Do not apply migrations automatically as part of local cleanup; run them through the project's controlled database workflow and verify RLS policies.

The test suite configures an isolated temporary SQLite database. Production uses externally configured database credentials; secrets are not stored in this document.
