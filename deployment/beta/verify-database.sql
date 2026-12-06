\set ON_ERROR_STOP on
begin read only;

do $verify$
declare
  relation_name text;
  relation_oid regclass;
  routine record;
begin
  foreach relation_name in array array[
    'zntx_records', 'zntx_scientific_jobs', 'zntx_scientific_embeddings',
    'zntx_statistics_artifacts', 'zntx_kg_versions', 'zntx_kg_entities', 'zntx_kg_names',
    'zntx_kg_edges', 'zntx_kg_evidence', 'zntx_kg_reviews', 'zntx_kg_snapshots',
    'zntx_lab_members', 'zntx_lab_records', 'zntx_lab_revisions', 'zntx_research_sessions'
  ] loop
    relation_oid := to_regclass('public.' || relation_name);
    if relation_oid is null or not exists (
      select 1 from pg_class where oid = relation_oid and relrowsecurity and relforcerowsecurity
    ) then
      raise exception 'Missing protected beta relation %', relation_name;
    end if;
    if has_table_privilege('anon', relation_oid, 'SELECT,INSERT,UPDATE,DELETE')
      or has_table_privilege('authenticated', relation_oid, 'SELECT,INSERT,UPDATE,DELETE')
      or not has_table_privilege('service_role', relation_oid, 'SELECT') then
      raise exception 'Unexpected beta grant on %', relation_name;
    end if;
  end loop;

  for routine in select p.oid, p.proname from pg_proc p join pg_namespace n on n.oid = p.pronamespace
    where n.nspname = 'public' and p.proname like 'zntx\_%' escape '\'
  loop
    if has_function_privilege('anon', routine.oid, 'EXECUTE')
      or has_function_privilege('authenticated', routine.oid, 'EXECUTE') then
      raise exception 'Browser grant on beta routine %', routine.proname;
    end if;
  end loop;

  if to_regprocedure('public.zntx_beta_purge_scopes(text[])') is null
    or not has_function_privilege('service_role', 'public.zntx_beta_purge_scopes(text[])', 'EXECUTE')
    or has_table_privilege('service_role', 'public.zntx_lab_revisions', 'DELETE') then
    raise exception 'Unexpected laboratory erasure privileges';
  end if;
  if not exists (
    select 1 from pg_extension e join pg_namespace n on n.oid = e.extnamespace
    where e.extname = 'vector' and n.nspname = 'extensions'
  ) then
    raise exception 'pgvector is missing from the extensions schema';
  end if;
  raise notice 'Verified private relations, restricted routines, laboratory erasure and pgvector.';
end
$verify$;
rollback;
