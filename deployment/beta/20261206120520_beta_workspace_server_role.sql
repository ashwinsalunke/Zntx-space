-- Apply only in the dedicated private-beta database after the normal migrations.
-- Other deployments retain the browser workspace capability and its RLS policy.
begin;
revoke all on public.zntx_records from public, anon, authenticated;
grant select, insert, update, delete on public.zntx_records to service_role;
revoke execute on function public.zntx_workspace_hash() from anon, authenticated;

-- The laboratory ledger stays append-only through its normal API. Account
-- erasure calls this bounded, transactional procedure from offline maintenance.
create or replace function public.zntx_beta_purge_scopes(p_workspaces text[])
returns void
language plpgsql
security definer
set search_path = ''
as $$
begin
  if coalesce(cardinality(p_workspaces), 0) not between 1 and 24
     or exists (select 1 from unnest(p_workspaces) as owners(owner)
                where owner is null or owner !~ '^[a-f0-9]{64}$') then
    raise exception 'Invalid beta workspace scope list' using errcode = '22023';
  end if;

  delete from public.zntx_kg_versions where workspace_hash = any(p_workspaces);
  delete from public.zntx_lab_revisions where workspace_hash = any(p_workspaces);
  delete from public.zntx_lab_records where workspace_hash = any(p_workspaces);
  delete from public.zntx_lab_members where workspace_hash = any(p_workspaces);
  delete from public.zntx_statistics_artifacts where workspace_hash = any(p_workspaces);
  delete from public.zntx_scientific_embeddings where workspace_hash = any(p_workspaces);
  delete from public.zntx_research_sessions where workspace_hash = any(p_workspaces);
  delete from public.zntx_scientific_jobs where workspace_hash = any(p_workspaces);
  delete from public.zntx_records where workspace_hash = any(p_workspaces);
end;
$$;
revoke all on function public.zntx_beta_purge_scopes(text[]) from public, anon, authenticated, service_role;
grant execute on function public.zntx_beta_purge_scopes(text[]) to service_role;
notify pgrst, 'reload schema';
commit;
