-- Syllabot database check. Paste into the Supabase SQL editor (or run `python -m syllabot check-db`).
-- Every row should say ok = true. Reads only; changes nothing.
select 'vector extension installed' as check, exists (select 1 from pg_extension where extname = 'vector') as ok
union all
select 'documents table exists', to_regclass('public.documents') is not null
union all
select 'chunks table exists', to_regclass('public.chunks') is not null
union all
select 'documents: row level security on (REST API blocked)',
       coalesce((select relrowsecurity from pg_class where oid = to_regclass('public.documents')), false)
union all
select 'chunks: row level security on (REST API blocked)',
       coalesce((select relrowsecurity from pg_class where oid = to_regclass('public.chunks')), false)
union all
select 'no policy lets anon/authenticated read chunks',
       not exists (
         select 1 from pg_policies
         where schemaname = 'public' and tablename in ('documents', 'chunks')
           and (roles && array['anon', 'authenticated', 'public']::name[])
       );
