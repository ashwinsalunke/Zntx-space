create table public.zntx_statistics_artifacts (
  workspace_hash text not null check (workspace_hash ~ '^[a-f0-9]{64}$'),
  report_id text not null check (report_id ~ '^[a-f0-9]{64}$'),
  kind text not null check (kind in ('dataset', 'analysis')),
  id text not null check (id ~ '^[a-f0-9]{64}$'),
  created_at timestamptz not null default now(),
  archived boolean not null default false,
  meta jsonb not null check (jsonb_typeof(meta) = 'object' and octet_length(meta::text) <= 20000),
  payload jsonb not null check (jsonb_typeof(payload) = 'object' and octet_length(payload::text) <= 2500000),
  primary key (workspace_hash, report_id, kind, id),
  foreign key (workspace_hash, report_id) references public.zntx_scientific_jobs(workspace_hash, id) on delete cascade,
  check (kind = 'dataset' or not archived)
);

create index zntx_statistics_kind_idx on public.zntx_statistics_artifacts (kind, workspace_hash);
create index zntx_statistics_report_idx on public.zntx_statistics_artifacts (workspace_hash, report_id, kind, created_at desc, id);

alter table public.zntx_statistics_artifacts enable row level security;
alter table public.zntx_statistics_artifacts force row level security;
revoke all on public.zntx_statistics_artifacts from public, anon, authenticated;
grant select, insert, update on public.zntx_statistics_artifacts to service_role;
create policy zntx_statistics_server on public.zntx_statistics_artifacts
  for all to service_role using (true) with check (true);
