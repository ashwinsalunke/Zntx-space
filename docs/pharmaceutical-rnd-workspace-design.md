# Pharmaceutical R&D workspace design

Phase 6 starts from `43c515c`. The project dashboard already groups saved literature and notebooks. Notebook notes autosave editable content. That contract works for writing but cannot serve as an attributable record of observations. Add an R&D view under Research Projects and link it from Notebooks. Keep the existing project, source and notebook IDs.

| Existing capability | Phase 6 change |
| --- | --- |
| Workspace token and project selector | Validate the same workspace and explicit project for every lab request. A separate lab credential identifies an owner, researcher or reviewer. |
| Report and document jobs | Link completed jobs, authorized originals, located measurements and digitized points. Continue to use the existing upload, status, cancellation and retry paths. |
| Statistics artifacts | Link an immutable dataset or analysis from the same project's report. Open the existing statistics view with the linked dataset or result selected. |
| Knowledge graph | Reuse the graph model for a private, revision-linked project projection. Connect approved records to source evidence without publishing private observations to workspace-wide graph memory. |
| Notebook and library | Link project notes and papers to records. Keep the existing notebook editor and saved literature collection. |
| Office exports and AI | Send a bounded report to private Express for DOCX conversion. Use the existing Gemini adapter only for consented, evidence-linked analysis review. |

## Storage and contracts

FastAPI owns `/api/lab`. A lab member table stores hashed credentials and server-assigned roles. A project record points to an immutable revision stream of experiment, protocol, formulation, sample, plan, milestone and report documents. Revisions carry an actor, timestamp, operation, review decision, SHA-256 digest, and previous revision digest. Concurrent updates compare the caller's revision and commit the new head with the event in one transaction. SQLite uses WAL and a write transaction. PostgREST uses an invoker transaction function with service-only grants and RLS. The existing workspace tables keep their current contracts. [Supabase Data API access controls](https://supabase.com/docs/guides/api/securing-your-api)

| API | Contract |
| --- | --- |
| `/api/lab/identity`, `/identity/bootstrap`, `/identities` | Open a lab session, create the initial owner once, or manage roles. Lab credentials travel in `X-Lab-Token`. |
| `/api/lab/projects/{project}` | List project records, authorized attachment candidates and activity. |
| `/api/lab/projects/{project}/records[/{id}]` | Create or reopen a record, or append an edit, state transition, observation, correction or review with `expectedRevision`. |
| `/api/lab/projects/{project}/records/{id}/revisions[/{revision}]` | Inspect attributable history and immutable version details. |
| `/api/lab/projects/{project}/compare`, `/graph` | Compare exact formulation versions and inspect the evidence behind private graph relationships. |
| `/api/lab/projects/{project}/records/{id}/assistant`, `/exports/{format}` | Review scope and evidence, or export a record-backed report and reproducibility bundle. |

## Delivery and acceptance

1. Implement reproducible storage, authorization, experiment and protocol state transitions, correction history and deterministic formulation accounting. Test role boundaries, concurrent saves and exact protocol pinning in both databases.
2. Add project, notes, report, compound, dataset, statistics and graph links. Verify source identity, original digests and locators. Generate report exports from exact revisions and exercise cancellation and recovery through the existing scientific jobs.
3. Build the project UI using the existing controls and styles. Verify project switching, record creation, reopening, reviewer actions and mobile layout. Run all suites and the production build, then test disposable Docker and Supabase environments and record the measurements and remaining release checks.
