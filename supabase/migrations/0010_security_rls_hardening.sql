-- 0010_security_rls_hardening.sql
-- Security hardening (see SECURITY_REPORT.md). Idempotent; safe to re-run.
--
-- Context: the FastAPI backend connects as the table owner and is unaffected by RLS.
-- RLS here protects the Supabase REST/Realtime API, which anyone holding the public
-- anon/publishable key can call directly. Only farm_crops, chat_messages and pest_reports
-- are accessed from the browser via supabase-js.

-- 1. RLS ON for every table in public (default deny where no policy exists).
do $$
declare t record;
begin
  for t in
    select c.relname
    from pg_class c join pg_namespace n on n.oid = c.relnamespace
    where n.nspname = 'public' and c.relkind in ('r', 'p') and not c.relrowsecurity
  loop
    execute format('alter table public.%I enable row level security', t.relname);
    raise notice 'RLS enabled on public.%', t.relname;
  end loop;
end $$;

-- 2. The anonymous role never writes anything directly.
do $$
declare t record;
begin
  for t in
    select c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace
    where n.nspname = 'public' and c.relkind in ('r', 'p')
  loop
    execute format('revoke insert, update, delete, truncate on public.%I from anon', t.relname);
  end loop;
end $$;

-- 3. users: the "Users update own profile" policy allowed a signed-in user to PATCH every
--    column of their own row via the REST API, including role, is_active, is_verified,
--    account_status, email, phone and password_hash (privilege escalation, suspension and
--    parental-consent bypass). Profile edits go through the FastAPI backend, so the
--    browser roles get no write privileges on users at all.
do $$
begin
  if to_regclass('public.users') is not null then
    execute 'revoke insert, update, delete, truncate on public.users from anon, authenticated';
    -- password_hash must never be readable through the API, even for one's own row.
    execute 'revoke select on public.users from anon, authenticated';
  end if;
end $$;

-- 4. chat_messages: owner-only (the app inserts {user_id, role, content}).
do $$
begin
  if to_regclass('public.chat_messages') is not null
     and exists (select 1 from information_schema.columns
                 where table_schema = 'public' and table_name = 'chat_messages' and column_name = 'user_id') then
    execute 'drop policy if exists chat_messages_owner_select on public.chat_messages';
    execute 'drop policy if exists chat_messages_owner_insert on public.chat_messages';
    execute 'drop policy if exists chat_messages_owner_delete on public.chat_messages';
    execute $p$create policy chat_messages_owner_select on public.chat_messages
             for select to authenticated using (user_id::text = (select auth.uid())::text)$p$;
    execute $p$create policy chat_messages_owner_insert on public.chat_messages
             for insert to authenticated with check (user_id::text = (select auth.uid())::text)$p$;
    execute $p$create policy chat_messages_owner_delete on public.chat_messages
             for delete to authenticated using (user_id::text = (select auth.uid())::text)$p$;
  end if;
end $$;

-- 5. pest_reports: community feed. Signed-in users may read the non-identifying columns of
--    all reports and insert only as themselves. user_id is never exposed to other users.
do $$
begin
  if to_regclass('public.pest_reports') is not null
     and exists (select 1 from information_schema.columns
                 where table_schema = 'public' and table_name = 'pest_reports' and column_name = 'user_id') then
    execute 'drop policy if exists pest_reports_read_all on public.pest_reports';
    execute 'drop policy if exists pest_reports_insert_own on public.pest_reports';
    execute $p$create policy pest_reports_read_all on public.pest_reports
             for select to authenticated using (true)$p$;
    execute $p$create policy pest_reports_insert_own on public.pest_reports
             for insert to authenticated with check (user_id::text = (select auth.uid())::text)$p$;
    execute 'revoke select, update, delete on public.pest_reports from anon, authenticated';
    execute 'grant select (id, crop, symptom, village, created_at) on public.pest_reports to authenticated';
    execute 'grant insert on public.pest_reports to authenticated';
  end if;
end $$;

-- 6. Report: tables that now have RLS but no policy (API access fully denied — intended
--    for backend-only tables). Review this list after applying.
do $$
declare t record;
begin
  for t in
    select c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace
    where n.nspname = 'public' and c.relkind in ('r', 'p')
      and not exists (select 1 from pg_policies p where p.schemaname = 'public' and p.tablename = c.relname)
  loop
    raise notice 'default-deny (no policy): public.%', t.relname;
  end loop;
end $$;
