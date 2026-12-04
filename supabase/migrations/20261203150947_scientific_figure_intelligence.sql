-- Figure processing reuses the durable scientific jobs and report parent references.
alter table public.zntx_scientific_jobs
  drop constraint zntx_scientific_jobs_kind_check,
  drop constraint zntx_scientific_parent_check,
  add constraint zntx_scientific_jobs_kind_check
    check (kind in ('document','molecule','report','analysis','figure')),
  add constraint zntx_scientific_parent_check
    check ((kind in ('analysis','figure')) = (parent_id is not null)
      and (parent_id is null or parent_id ~ '^[a-f0-9]{64}$'));
