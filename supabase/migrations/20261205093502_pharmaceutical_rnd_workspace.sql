-- Private Phase 6 storage. Workspace and lab capabilities are verified by FastAPI.
create table public.zntx_lab_members (
  workspace_hash text not null check (workspace_hash ~ '^[a-f0-9]{64}$'),
  id text not null check (id ~ '^[a-f0-9]{32}$'),
  secret_hash text not null check (secret_hash ~ '^[a-f0-9]{64}$'),
  label text not null check (length(label) between 1 and 100),
  role text not null check (role in ('owner', 'researcher', 'reviewer')),
  created_at timestamptz not null,
  revoked_at timestamptz,
  primary key (workspace_hash, id),
  unique (workspace_hash, secret_hash)
);
create unique index zntx_lab_one_owner on public.zntx_lab_members (workspace_hash) where role = 'owner';

create table public.zntx_lab_records (
  workspace_hash text not null,
  project_id text not null check (project_id ~ '^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$'),
  id text not null check (id ~ '^[a-f0-9]{32}$'),
  kind text not null check (kind in ('experiment','protocol','formulation','sample','plan','milestone','report')),
  author_id text not null,
  title text not null check (length(title) between 1 and 160),
  status text not null check (status in ('draft','in_progress','completed','under_review','archived')),
  revision integer not null check (revision between 1 and 80),
  history_bytes integer not null check (history_bytes > 0),
  created_at timestamptz not null,
  updated_at timestamptz not null,
  primary key (workspace_hash, project_id, id),
  foreign key (workspace_hash, author_id) references public.zntx_lab_members (workspace_hash, id)
);
create index zntx_lab_record_order on public.zntx_lab_records (workspace_hash, project_id, updated_at desc, id);
create index zntx_lab_record_author on public.zntx_lab_records (workspace_hash, author_id);

create table public.zntx_lab_revisions (
  workspace_hash text not null,
  project_id text not null,
  record_id text not null,
  revision integer not null check (revision between 1 and 80),
  created_at timestamptz not null,
  actor_id text not null,
  action text not null,
  title text not null,
  status text not null,
  digest text not null check (digest ~ '^[a-f0-9]{64}$'),
  previous_digest text check (previous_digest is null or previous_digest ~ '^[a-f0-9]{64}$'),
  entry jsonb not null check (jsonb_typeof(entry) = 'object' and octet_length(entry::text) <= 125000),
  primary key (workspace_hash, project_id, record_id, revision),
  foreign key (workspace_hash, project_id, record_id) references public.zntx_lab_records (workspace_hash, project_id, id),
  foreign key (workspace_hash, actor_id) references public.zntx_lab_members (workspace_hash, id)
);
create index zntx_lab_timeline on public.zntx_lab_revisions (workspace_hash, project_id, created_at desc, record_id, revision);
create index zntx_lab_revision_actor on public.zntx_lab_revisions (workspace_hash, actor_id);

alter table public.zntx_lab_members enable row level security;
alter table public.zntx_lab_records enable row level security;
alter table public.zntx_lab_revisions enable row level security;
alter table public.zntx_lab_members force row level security;
alter table public.zntx_lab_records force row level security;
alter table public.zntx_lab_revisions force row level security;
revoke all on table public.zntx_lab_members, public.zntx_lab_records, public.zntx_lab_revisions
  from public, anon, authenticated, service_role;
grant select, insert, update (revoked_at) on public.zntx_lab_members to service_role;
grant select, insert, update (title, status, revision, history_bytes, updated_at) on public.zntx_lab_records to service_role;
grant select, insert on public.zntx_lab_revisions to service_role;

create function public.zntx_lab_member_change(p_workspace text, p_actor text, p_action text, p_member jsonb)
returns text language plpgsql security invoker set search_path = '' as $$
begin
  perform pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('scrapetx_lab:' || p_workspace, 0));
  if p_action = 'bootstrap' then
    if exists (select 1 from public.zntx_lab_members where workspace_hash = p_workspace and role = 'owner') then
      return 'initialized';
    end if;
  elsif not exists (
    select 1 from public.zntx_lab_members where workspace_hash = p_workspace and id = p_actor and role = 'owner' and revoked_at is null
  ) then
    return 'forbidden';
  end if;

  if p_action = 'revoke' then
    update public.zntx_lab_members set revoked_at = (p_member->>'at')::timestamptz
      where workspace_hash = p_workspace and id = p_member->>'id' and role <> 'owner' and revoked_at is null;
    if not found then return 'missing'; end if;
  elsif p_action in ('bootstrap','issue') then
    if (select count(*) from public.zntx_lab_members where workspace_hash = p_workspace) >= 64 then
      return 'limit';
    end if;
    insert into public.zntx_lab_members (workspace_hash, id, secret_hash, label, role, created_at)
      values (p_workspace, p_member->>'id', p_member->>'secret_hash', p_member->>'label',
        case when p_action = 'bootstrap' then 'owner' else p_member->>'role' end, (p_member->>'at')::timestamptz);
  else
    return 'invalid';
  end if;
  return 'ok';
end;
$$;

create function public.zntx_lab_commit(
  p_workspace text, p_project text, p_id text, p_kind text, p_expected integer, p_digest text,
  p_previous text, p_bytes integer, p_entry jsonb
) returns text language plpgsql security invoker set search_path = '' as $$
declare
  lab_actor text := p_entry->'actor'->>'id';
  lab_title text := p_entry->>'title';
  lab_status text := p_entry->>'status';
  lab_at timestamptz := (p_entry->>'recordedAt')::timestamptz;
begin
  perform pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('scrapetx_lab:' || p_workspace, 0));
  if not exists (
    select 1 from public.zntx_lab_members where workspace_hash = p_workspace and id = lab_actor and revoked_at is null
  ) then
    return 'forbidden';
  end if;

  if p_expected = 0 and exists (
    select 1 from public.zntx_lab_records where workspace_hash = p_workspace and project_id = p_project and id = p_id
  ) then return 'conflict'; end if;
  if p_expected > 0 and not exists (
    select 1 from public.zntx_lab_revisions where workspace_hash = p_workspace and project_id = p_project
      and record_id = p_id and revision = p_expected and digest = p_previous
  ) then return 'conflict'; end if;
  if p_expected >= 80 or p_bytes < 1 or p_bytes > 96000 or (
    select coalesce(sum(history_bytes), 0) from public.zntx_lab_records where workspace_hash = p_workspace
  ) + p_bytes > 24000000 or (
    select coalesce(sum(history_bytes), 0) from public.zntx_lab_records where workspace_hash = p_workspace and project_id = p_project
  ) + p_bytes > 8000000 then return 'limit'; end if;

  if p_expected = 0 then
    if (select count(*) from public.zntx_lab_records where workspace_hash = p_workspace) >= 160 or (
      select count(*) from public.zntx_lab_records where workspace_hash = p_workspace and project_id = p_project
    ) >= 64 then return 'limit'; end if;
    insert into public.zntx_lab_records (
      workspace_hash, project_id, id, kind, author_id, title, status, revision, history_bytes, created_at, updated_at
    ) values (p_workspace, p_project, p_id, p_kind, lab_actor, lab_title, lab_status, 1, p_bytes, lab_at, lab_at);
  else
    update public.zntx_lab_records set revision = p_expected + 1, title = lab_title, status = lab_status,
      history_bytes = history_bytes + p_bytes, updated_at = lab_at
      where workspace_hash = p_workspace and project_id = p_project and id = p_id and revision = p_expected;
    if not found then return 'conflict'; end if;
  end if;

  insert into public.zntx_lab_revisions (
    workspace_hash, project_id, record_id, revision, created_at, actor_id, action, title, status, digest, previous_digest, entry
  ) values (
    p_workspace, p_project, p_id, p_expected + 1, lab_at, lab_actor, p_entry->>'action', lab_title, lab_status, p_digest, p_previous, p_entry
  );
  return 'ok';
end;
$$;

create function public.zntx_lab_heads(p_workspace text, p_project text)
returns table (record_id text, revision integer, title text, status text, digest text, entry jsonb, kind text)
language sql stable security invoker set search_path = '' as $$
  select v.record_id, v.revision, v.title, v.status, v.digest, v.entry, r.kind
  from public.zntx_lab_records as r
  join public.zntx_lab_revisions as v
    on (v.workspace_hash, v.project_id, v.record_id, v.revision) = (r.workspace_hash, r.project_id, r.id, r.revision)
  where r.workspace_hash = p_workspace and r.project_id = p_project
  order by r.updated_at desc, r.id
  limit 64;
$$;

revoke all on function public.zntx_lab_member_change(text,text,text,jsonb) from public, anon, authenticated, service_role;
revoke all on function public.zntx_lab_commit(text,text,text,text,integer,text,text,integer,jsonb) from public, anon, authenticated, service_role;
revoke all on function public.zntx_lab_heads(text,text) from public, anon, authenticated, service_role;
grant execute on function public.zntx_lab_member_change(text,text,text,jsonb) to service_role;
grant execute on function public.zntx_lab_commit(text,text,text,text,integer,text,text,integer,jsonb) to service_role;
grant execute on function public.zntx_lab_heads(text,text) to service_role;
