create schema if not exists extensions;
create extension if not exists vector with schema extensions;

alter table public.zntx_scientific_jobs
  drop constraint zntx_scientific_jobs_kind_check,
  add constraint zntx_scientific_jobs_kind_check check (kind in ('document','molecule','report','analysis')),
  add column parent_id text,
  add column usage_log jsonb not null default '[]'::jsonb,
  add constraint zntx_scientific_parent_check check (
    (kind = 'analysis') = (parent_id is not null)
    and (parent_id is null or parent_id ~ '^[a-f0-9]{64}$')
  ),
  add constraint zntx_scientific_usage_check check (
    jsonb_typeof(usage_log) = 'array' and jsonb_array_length(usage_log) <= 16 and octet_length(usage_log::text) <= 8000
  ),
  add foreign key (workspace_hash, parent_id) references public.zntx_scientific_jobs (workspace_hash, id);

create index zntx_scientific_parent_idx on public.zntx_scientific_jobs (workspace_hash, parent_id, project_id, created_at desc)
  where parent_id is not null;

create table public.zntx_scientific_embeddings (
  workspace_hash text not null check (workspace_hash ~ '^[a-f0-9]{64}$'),
  project_hash text not null check (project_hash ~ '^[a-f0-9]{64}$'),
  signature text not null check (signature ~ '^[a-f0-9]{64}$'),
  cache_key text not null check (cache_key ~ '^[a-f0-9]{64}$'),
  embedding extensions.vector(768) not null,
  created_at timestamptz not null default now(),
  primary key (workspace_hash, project_hash, signature, cache_key)
);

create index zntx_scientific_embeddings_age on public.zntx_scientific_embeddings
  (workspace_hash, project_hash, created_at desc, cache_key);

alter table public.zntx_scientific_embeddings enable row level security;
alter table public.zntx_scientific_embeddings force row level security;
revoke all on public.zntx_scientific_embeddings from public, anon, authenticated;
grant select, insert, update, delete on public.zntx_scientific_embeddings to service_role;
create policy zntx_scientific_embeddings_server on public.zntx_scientific_embeddings
  for all to service_role using (true) with check (true);

create function public.zntx_rank_scientific_embeddings(
  p_workspace text, p_project text, p_signature text, p_keys text[], p_query extensions.vector
) returns table(cache_key text, similarity double precision)
language sql stable security invoker
set search_path = ''
as $$
  select e.cache_key, 1 - (e.embedding operator(extensions.<=>) p_query) as similarity
  from public.zntx_scientific_embeddings e
  where e.workspace_hash = p_workspace and e.project_hash = p_project and e.signature = p_signature
    and e.cache_key = any(p_keys) and cardinality(p_keys) between 1 and 32
    and e.created_at > statement_timestamp() - interval '30 days'
  order by e.embedding operator(extensions.<=>) p_query, e.cache_key
$$;
revoke all on function public.zntx_rank_scientific_embeddings(text,text,text,text[],extensions.vector) from public, anon, authenticated;
grant execute on function public.zntx_rank_scientific_embeddings(text,text,text,text[],extensions.vector) to service_role;

-- Serialize pruning and insertion for one scope so concurrent cache writes stay bounded.
create function public.zntx_save_scientific_embeddings(
  p_workspace text, p_project text, p_signature text, p_entries jsonb
) returns integer
language plpgsql security invoker
set search_path = ''
as $$
begin
  if jsonb_array_length(p_entries) not between 1 and 33 then
    raise exception 'Invalid embedding batch size';
  end if;
  perform pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(p_workspace || p_project, 0));
  insert into public.zntx_scientific_embeddings (workspace_hash, project_hash, signature, cache_key, embedding)
  select p_workspace, p_project, p_signature, entry->>'key', (entry->>'embedding')::extensions.vector(768)
  from jsonb_array_elements(p_entries) as entry
  on conflict (workspace_hash, project_hash, signature, cache_key)
  do update set embedding = excluded.embedding, created_at = now();

  delete from public.zntx_scientific_embeddings e
  where e.workspace_hash = p_workspace and e.project_hash = p_project
    and (e.created_at <= statement_timestamp() - interval '30 days' or (e.signature,e.cache_key) in (
      select v.signature, v.cache_key from public.zntx_scientific_embeddings v
      where v.workspace_hash = p_workspace and v.project_hash = p_project
      order by v.created_at desc, v.signature, v.cache_key offset 256
    ));
  return jsonb_array_length(p_entries);
end
$$;
revoke all on function public.zntx_save_scientific_embeddings(text,text,text,jsonb) from public, anon, authenticated;
grant execute on function public.zntx_save_scientific_embeddings(text,text,text,jsonb) to service_role;
