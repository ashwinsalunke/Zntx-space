-- The Express server is the authority for scientific job transitions and evidence.
-- Browser roles cannot read or mutate these rows, even with a workspace capability.
create table public.zntx_scientific_jobs (
  workspace_hash text not null check (workspace_hash ~ '^[a-f0-9]{64}$'),
  id text not null check (id ~ '^[a-f0-9]{64}$'),
  project_id text not null default '' check (char_length(project_id) <= 512),
  kind text not null check (kind in ('document','molecule','report')),
  title text not null check (char_length(title) between 1 and 320),
  status text not null check (status in ('queued','running','completed','failed','cancelled')),
  stage text not null check (char_length(stage) <= 120),
  progress integer not null check (progress between 0 and 100),
  attempt integer not null default 0 check (attempt between 0 and 3),
  revision integer not null default 0 check (revision >= 0),
  input_bytes integer not null default 0 check (input_bytes between 0 and 8388608),
  input jsonb not null check (jsonb_typeof(input) = 'object' and octet_length(input::text) <= 32000),
  result jsonb check (result is null or (jsonb_typeof(result) = 'object' and octet_length(result::text) <= 5300000)),
  error text check (char_length(error) <= 300),
  lease_until timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key (workspace_hash, id),
  check ((status = 'running') = (lease_until is not null)),
  check ((status = 'completed') = (result is not null))
);

create index zntx_scientific_project_idx on public.zntx_scientific_jobs
  (workspace_hash, project_id, updated_at desc);
create index zntx_scientific_queue_idx on public.zntx_scientific_jobs (created_at)
  where status = 'queued';
create index zntx_scientific_lease_idx on public.zntx_scientific_jobs (lease_until)
  where status = 'running';

alter table public.zntx_scientific_jobs enable row level security;
alter table public.zntx_scientific_jobs force row level security;
revoke all on public.zntx_scientific_jobs from public, anon, authenticated;
grant select, insert, update on public.zntx_scientific_jobs to service_role;
create policy zntx_scientific_server on public.zntx_scientific_jobs
  for all to service_role using (true) with check (true);
