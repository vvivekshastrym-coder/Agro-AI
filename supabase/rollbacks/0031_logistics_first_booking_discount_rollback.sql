-- Undo 0031. Deploy the previous code first: the new code reads this column.
alter table public.lg_bookings drop column if exists discount_paise;
