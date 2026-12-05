-- Research sessions share the lease protocol with scientific jobs, with separate access and retention.
create table public.zntx_research_sessions (
  workspace_hash text not null check (workspace_hash ~ '^[a-f0-9]{64}$'),
  id text not null check (id ~ '^[a-f0-9]{64}$'),
  project_id text not null check (project_id ~ '^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$'),
  scope_actor text not null default '' check (scope_actor = '' or scope_actor ~ '^[a-f0-9]{32}$'),
  kind text not null check (kind = 'research-session'),
  title text not null check (char_length(title) between 1 and 320),
  status text not null check (status in ('queued','running','completed','failed','cancelled')),
  stage text not null check (char_length(stage) <= 120),
  progress integer not null check (progress between 0 and 100),
  attempt integer not null default 0 check (attempt between 0 and 3),
  revision integer not null default 0 check (revision >= 0),
  input_bytes integer not null default 0 check (input_bytes between 0 and 32000),
  input jsonb not null check (jsonb_typeof(input) = 'object' and octet_length(input::text) <= 32000),
  result jsonb check (result is null or (jsonb_typeof(result) = 'object' and octet_length(result::text) <= 600000)),
  checkpoint jsonb check (checkpoint is null or (jsonb_typeof(checkpoint) = 'object' and octet_length(checkpoint::text) <= 600000)),
  error text check (char_length(error) <= 300),
  lease_until timestamptz,
  parent_id text,
  usage_log jsonb not null default '[]' check (jsonb_typeof(usage_log) = 'array' and jsonb_array_length(usage_log) <= 16),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key (workspace_hash, id),
  check ((status = 'running') = (lease_until is not null)),
  check ((status = 'completed') = (result is not null))
);

create index zntx_research_scope on public.zntx_research_sessions (workspace_hash, project_id, scope_actor, updated_at desc);
create index zntx_research_queue on public.zntx_research_sessions (created_at, id) where status = 'queued';
create index zntx_research_lease on public.zntx_research_sessions (lease_until) where status = 'running';
create index zntx_research_expiry on public.zntx_research_sessions (updated_at)
  where status in ('completed','cancelled','failed');

alter table public.zntx_research_sessions enable row level security;
alter table public.zntx_research_sessions force row level security;
revoke all on public.zntx_research_sessions from public, anon, authenticated, service_role;
grant select, insert, update, delete on public.zntx_research_sessions to service_role;
