-- Web account-deletion requests for an email or phone with no account have no user to point at.
-- Apply BEFORE deploying the code that relies on it. Changes no rows.
alter table public.data_requests alter column user_id drop not null;
