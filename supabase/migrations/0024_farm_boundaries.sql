-- Farm outlines drawn by farmers. Read and written only by the backend.
CREATE TABLE IF NOT EXISTS public.farm_boundaries (
    id              varchar PRIMARY KEY,
    user_id         varchar NOT NULL,
    farm_ref        varchar(64),
    name            varchar(80) NOT NULL,
    points          json NOT NULL,
    area_m2         double precision NOT NULL,
    consent_version varchar(40) NOT NULL,
    consented_at    timestamptz NOT NULL DEFAULT now(),
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_farm_boundaries_user_id ON public.farm_boundaries (user_id);
ALTER TABLE public.farm_boundaries ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.farm_boundaries FROM anon, authenticated;
