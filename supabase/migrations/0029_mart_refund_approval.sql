-- Mart refunds: staff and Admin request, only the Super Admin approves or rejects (File 27, R1.2).
-- Adds two statuses. Apply BEFORE deploying the code that uses them. Changes no rows.
alter table public.mart_refunds drop constraint if exists mart_refunds_status_check;
alter table public.mart_refunds add constraint mart_refunds_status_check
  check (status in ('requested','rejected','pending','processed','failed','manual_pending','manual_done'));
