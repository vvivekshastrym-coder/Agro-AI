-- Turns transport booking ON (app only, all of Karnataka). Run in the Supabase SQL editor of the LIVE project.
-- All or nothing. Safe to run again: the first backup copy is kept.
begin;

-- 1. Keep a copy of what is there now
create schema if not exists backup_logistics_on;
create table if not exists backup_logistics_on.platform_settings as select * from public.platform_settings;
create table if not exists backup_logistics_on.platform_features as select * from public.platform_features;
create table if not exists backup_logistics_on.app_feature_configs as select * from public.app_feature_configs;
create table if not exists backup_logistics_on.lg_fee_slabs as select * from public.lg_fee_slabs;
create table if not exists backup_logistics_on.lg_village_fees as select * from public.lg_village_fees;

-- 2. Booking fee table: Rs 70 / 100 / 130 / 160, then Rs 30 per extra 10 km (only if none is published)
insert into public.lg_fee_slabs (id, version, from_km, to_km, fee_paise, step_paise, active, effective_from, created_at)
select gen_random_uuid()::text, (select coalesce(max(version), 0) + 1 from public.lg_fee_slabs),
       s.a, s.b, s.fee, s.step, true, now(), now()
from (values (0, 10, 7000, null::int), (11, 20, 10000, null), (21, 30, 13000, null), (31, 40, 16000, 3000))
     as s(a, b, fee, step)
where not exists (select 1 from public.lg_fee_slabs where active);

-- 3. Booking settings: every district and every village of Karnataka (other settings are kept)
insert into public.platform_settings (key, value, updated_at)
select 'logistics_settings',
       (json_populate_record(null::public.platform_settings, json_build_object('value', json_build_object(
          'booking_enabled', true,
          'any_village_in_open_district', true,
          'pilot_districts', json_build_array(json_build_object('state', 'Karnataka', 'district', '*')))))).value,
       now()
on conflict (key) do update set updated_at = now(), value =
  (json_populate_record(null::public.platform_settings, json_build_object('value',
     platform_settings.value::jsonb || excluded.value::jsonb))).value;

-- 4. The two switches. The website stays "get the app".
insert into public.platform_features (key, name, state, implemented, config, revision, changed_at)
select r.key, r.name, r.state, r.implemented, r.config, r.revision, r.changed_at
from json_populate_record(null::public.platform_features, json_build_object(
  'key', 'logistics_booking', 'name', 'Logistics booking (app)', 'state', 'enabled',
  'implemented', true, 'config', json_build_object(), 'revision', 1, 'changed_at', now())) r
on conflict (key) do update set state = 'enabled', changed_at = now();

update public.app_feature_configs
set enabled_globally = true, app_mode = 'full', web_mode = 'preview_app_required', updated_at = now()
where feature_key = 'logistics_booking';

commit;

-- Check: every line should show true
select 'settings' as item, (value::jsonb ->> 'booking_enabled') = 'true' as ok
  from public.platform_settings where key = 'logistics_settings'
union all select 'booking switch', state = 'enabled' from public.platform_features where key = 'logistics_booking'
union all select 'app switch', coalesce(bool_or(enabled_globally and app_mode = 'full'), false)
  from public.app_feature_configs where feature_key = 'logistics_booking'
union all select 'fee table', count(*) > 0 from public.lg_fee_slabs where active
union all select 'all of Karnataka', (value::jsonb ->> 'any_village_in_open_district') = 'true'
                 and value::jsonb -> 'pilot_districts' @> '[{"district": "*"}]'
  from public.platform_settings where key = 'logistics_settings';
