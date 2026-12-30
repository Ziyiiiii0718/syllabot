-- Syllabot database check. Paste into the Supabase SQL editor (or run `python -m syllabot check-db`).
-- Every row should say ok = true. Reads only; changes nothing.
-- Tables are looked up in the current schema (public on Supabase).
select 'vector extension installed' as check, exists (select 1 from pg_extension where extname = 'vector') as ok
union all
select 'documents table exists', to_regclass(current_schema() || '.documents') is not null
union all
select 'chunks table exists', to_regclass(current_schema() || '.chunks') is not null
union all
select 'quest_banks table exists', to_regclass(current_schema() || '.quest_banks') is not null
union all
select 'quest_progress table exists', to_regclass(current_schema() || '.quest_progress') is not null
union all
select 'quest_rooms table exists', to_regclass(current_schema() || '.quest_rooms') is not null
union all
select t || ': row level security on (REST API blocked)',
       coalesce((select relrowsecurity from pg_class where oid = to_regclass(current_schema() || '.' || t)), false)
from unnest(array['documents', 'chunks', 'quest_banks', 'quest_progress', 'quest_rooms']) as t
union all
select 'no policy lets anon/authenticated read Syllabot tables',
       not exists (
         select 1 from pg_policies
         where schemaname = current_schema()
           and tablename in ('documents', 'chunks', 'quest_banks', 'quest_progress', 'quest_rooms')
           and (roles && array['anon', 'authenticated', 'public']::name[])
       );
