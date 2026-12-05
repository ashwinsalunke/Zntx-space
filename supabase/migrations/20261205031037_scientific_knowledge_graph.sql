alter table public.zntx_scientific_jobs
  drop constraint zntx_scientific_jobs_kind_check,
  drop constraint zntx_scientific_parent_check,
  add constraint zntx_scientific_jobs_kind_check
    check (kind in ('document','molecule','report','analysis','figure','knowledge-graph')),
  add constraint zntx_scientific_parent_check
    check ((kind in ('analysis','figure','knowledge-graph')) = (parent_id is not null)
      and (parent_id is null or parent_id ~ '^[a-f0-9]{64}$'));

create table public.zntx_kg_versions (
  workspace_hash text not null, id text not null, project_id text not null, report_id text not null,
  created_at timestamptz not null default now(), deleted boolean not null default false, meta jsonb not null,
  primary key (workspace_hash,id),
  foreign key (workspace_hash,id) references public.zntx_scientific_jobs (workspace_hash,id),
  foreign key (workspace_hash,report_id) references public.zntx_scientific_jobs (workspace_hash,id),
  check (jsonb_typeof(meta) = 'object' and octet_length(meta::text) <= 16000)
);
create index zntx_kg_versions_report_idx on public.zntx_kg_versions (workspace_hash,report_id,created_at desc);

create table public.zntx_kg_entities (
  workspace_hash text not null, version_id text not null, id text not null,
  kind text not null, label text not null, qualifier text not null, attributes jsonb not null,
  primary key (workspace_hash,version_id,id),
  foreign key (workspace_hash,version_id) references public.zntx_kg_versions (workspace_hash,id) on delete cascade,
  check (char_length(label) between 1 and 180 and char_length(qualifier) <= 180),
  check (char_length(kind) between 1 and 30 and jsonb_typeof(attributes) = 'object')
);

create table public.zntx_kg_names (
  workspace_hash text not null, version_id text not null, entity text not null,
  namespace text not null, value text not null, normalized text not null, url text not null,
  primary key (workspace_hash,version_id,entity,namespace,normalized),
  foreign key (workspace_hash,version_id,entity) references public.zntx_kg_entities (workspace_hash,version_id,id) on delete cascade,
  check (char_length(value) between 1 and 210 and char_length(namespace) <= 20 and char_length(url) <= 500)
);
create index zntx_kg_names_lookup_idx on public.zntx_kg_names (workspace_hash,version_id,namespace,normalized);

create table public.zntx_kg_edges (
  workspace_hash text not null, version_id text not null, id text not null, subject text not null, object text not null,
  predicate text not null, revision integer not null default 0, decision text,
  primary key (workspace_hash,version_id,id),
  foreign key (workspace_hash,version_id,subject) references public.zntx_kg_entities (workspace_hash,version_id,id) on delete cascade,
  foreign key (workspace_hash,version_id,object) references public.zntx_kg_entities (workspace_hash,version_id,id) on delete cascade,
  check (subject <> object and char_length(predicate) between 1 and 40),
  check ((revision between 1 and 12 and decision in ('verified','rejected','pending') and decision is not null)
    or (revision = 0 and decision is null))
);
create index zntx_kg_edges_subject_idx on public.zntx_kg_edges (workspace_hash,version_id,subject,predicate);
create index zntx_kg_edges_object_idx on public.zntx_kg_edges (workspace_hash,version_id,object,predicate);

create table public.zntx_kg_evidence (
  workspace_hash text not null, version_id text not null, id text not null, edge text not null,
  polarity text not null, category text not null, method text not null, status text not null, context jsonb not null, source jsonb not null,
  primary key (workspace_hash,version_id,id),
  foreign key (workspace_hash,version_id,edge) references public.zntx_kg_edges (workspace_hash,version_id,id) on delete cascade,
  check (polarity in ('supports','contradicts')),
  check (category in ('observed','calculated','predicted','proposed','externally-curated')),
  check (status in ('source-matched','needs-review') and char_length(method) between 1 and 80),
  check (jsonb_typeof(context) = 'object' and jsonb_typeof(source) = 'object' and source ? 'sourceId')
);
create index zntx_kg_evidence_edge_idx on public.zntx_kg_evidence (workspace_hash,version_id,edge);

create table public.zntx_kg_reviews (
  workspace_hash text not null, version_id text not null, edge text not null,
  revision integer not null, decision text not null, note text not null, created_at timestamptz not null default now(),
  primary key (workspace_hash,version_id,edge,revision),
  foreign key (workspace_hash,version_id,edge) references public.zntx_kg_edges (workspace_hash,version_id,id) on delete cascade,
  check (revision between 1 and 12 and decision in ('verified','rejected','pending') and char_length(note) between 1 and 500)
);

create table public.zntx_kg_snapshots (
  workspace_hash text not null, version_id text not null, id text not null, label text not null,
  shared boolean not null default false, created_at timestamptz not null default now(), data jsonb not null,
  primary key (workspace_hash,version_id,id),
  foreign key (workspace_hash,version_id) references public.zntx_kg_versions (workspace_hash,id) on delete cascade,
  check (char_length(label) between 1 and 100 and jsonb_typeof(data) = 'object' and octet_length(data::text) <= 75000)
);
create index zntx_kg_memory_idx on public.zntx_kg_snapshots (workspace_hash,created_at desc) where shared;

do $permissions$
declare relation_name text;
begin
  foreach relation_name in array array['versions','entities','names','edges','evidence','reviews','snapshots'] loop
    execute format('alter table public.%I enable row level security', 'zntx_kg_' || relation_name);
    execute format('alter table public.%I force row level security', 'zntx_kg_' || relation_name);
    execute format('revoke all on public.%I from public, anon, authenticated', 'zntx_kg_' || relation_name);
    execute format('grant select, insert, update, delete on public.%I to service_role', 'zntx_kg_' || relation_name);
  end loop;
end
$permissions$;

create function public.zntx_kg_publish(p_owner text, p_id text, p_revision integer, p_meta jsonb, p_packet jsonb)
returns boolean language plpgsql security invoker set search_path = '' as $body$
declare current_job public.zntx_scientific_jobs%rowtype;
begin
  if octet_length(p_packet::text) > 1900000 or jsonb_array_length(p_packet->'entities') > 480
     or jsonb_array_length(p_packet->'edges') > 500 or jsonb_array_length(p_packet->'names') > 960
     or jsonb_array_length(p_packet->'evidence') > 640 then
    raise exception 'Graph publication exceeds the storage bounds';
  end if;
  select * into current_job from public.zntx_scientific_jobs
    where workspace_hash = p_owner and id = p_id and revision = p_revision
      and kind = 'knowledge-graph' and status = 'running' for update;
  if not found then return false; end if;

  insert into public.zntx_kg_versions (workspace_hash,id,project_id,report_id,meta)
    values (p_owner,p_id,current_job.project_id,current_job.parent_id,p_meta);
  insert into public.zntx_kg_entities (workspace_hash,version_id,id,kind,label,qualifier,attributes)
    select p_owner,p_id,id,kind,label,qualifier,attributes
    from jsonb_to_recordset(p_packet->'entities') as x(id text,kind text,label text,qualifier text,attributes jsonb);
  insert into public.zntx_kg_names (workspace_hash,version_id,entity,namespace,value,normalized,url)
    select p_owner,p_id,entity,namespace,value,normalized,url
    from jsonb_to_recordset(p_packet->'names') as x(entity text,namespace text,value text,normalized text,url text);
  insert into public.zntx_kg_edges (workspace_hash,version_id,id,subject,predicate,object)
    select p_owner,p_id,id,subject,predicate,object
    from jsonb_to_recordset(p_packet->'edges') as x(id text,subject text,predicate text,object text);
  insert into public.zntx_kg_evidence (workspace_hash,version_id,id,edge,polarity,category,method,status,context,source)
    select p_owner,p_id,id,edge,polarity,category,method,status,context,source
    from jsonb_to_recordset(p_packet->'evidence') as x(id text,edge text,polarity text,category text,method text,status text,context jsonb,source jsonb);
  update public.zntx_scientific_jobs set status = 'completed', stage = 'Complete', progress = 100,
    lease_until = null, revision = revision + 1, result = p_meta, updated_at = now()
    where workspace_hash = p_owner and id = p_id;
  return true;
end
$body$;

create function public.zntx_kg_review(p_owner text, p_version text, p_edge text, p_revision integer, p_decision text, p_note text)
returns boolean language plpgsql security invoker set search_path = '' as $body$
begin
  update public.zntx_kg_edges set revision = revision + 1, decision = p_decision
    where workspace_hash = p_owner and version_id = p_version and id = p_edge and revision = p_revision and revision < 12;
  if not found then return false; end if;
  insert into public.zntx_kg_reviews (workspace_hash,version_id,edge,revision,decision,note)
    values (p_owner,p_version,p_edge,p_revision + 1,p_decision,p_note);
  return true;
end
$body$;

create function public.zntx_kg_remove(p_owner text, p_id text)
returns boolean language plpgsql security invoker set search_path = '' as $body$
begin
  update public.zntx_kg_versions set deleted = true, meta = '{}' where workspace_hash = p_owner and id = p_id and not deleted;
  if not found then return false; end if;
  delete from public.zntx_kg_entities where workspace_hash = p_owner and version_id = p_id;
  delete from public.zntx_kg_snapshots where workspace_hash = p_owner and version_id = p_id;
  return true;
end
$body$;

create function public.zntx_kg_snapshot(p_owner text, p_version text, p_entry jsonb)
returns boolean language plpgsql security invoker set search_path = '' as $body$
begin
  perform id from public.zntx_kg_versions where workspace_hash = p_owner and id = p_version and not deleted for update;
  if not found then return false; end if;
  if (select count(*) from public.zntx_kg_snapshots where workspace_hash = p_owner and version_id = p_version) >= 12
    then return false; end if;
  insert into public.zntx_kg_snapshots (workspace_hash,version_id,id,label,shared,created_at,data)
    values (p_owner,p_version,p_entry->>'id',p_entry->>'label',(p_entry->>'shared')::boolean,
      (p_entry->>'created_at')::timestamptz,p_entry->'data');
  return true;
end
$body$;

revoke all on function public.zntx_kg_publish(text,text,integer,jsonb,jsonb),
  public.zntx_kg_review(text,text,text,integer,text,text), public.zntx_kg_remove(text,text),
  public.zntx_kg_snapshot(text,text,jsonb) from public, anon, authenticated;
grant execute on function public.zntx_kg_publish(text,text,integer,jsonb,jsonb),
  public.zntx_kg_review(text,text,text,integer,text,text), public.zntx_kg_remove(text,text),
  public.zntx_kg_snapshot(text,text,jsonb) to service_role;
