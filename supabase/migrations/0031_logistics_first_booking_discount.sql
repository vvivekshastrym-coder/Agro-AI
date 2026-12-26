-- File 29: first-3-bookings discount promised to a booking, in paise. Safe to run twice. Back up first.
alter table public.lg_bookings add column if not exists discount_paise integer not null default 0;
