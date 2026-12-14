-- Removes every saved farm outline. Export the table first if the data is wanted.
DROP TABLE IF EXISTS public.farm_boundaries;
DELETE FROM drone_schema_migrations WHERE name = 'farm_boundaries_v1';
