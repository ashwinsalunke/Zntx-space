# Scientific intelligence and Phase 1 stabilization

## Phase 1 audit

| Requirement | What is in the repository | Stabilization check |
| --- | --- | --- |
| Independent scientific service | Express calls a bearer-authenticated FastAPI service. A bounded subprocess handles PDF, JATS, dataset and molecule work. | Test denied credentials, interrupted workers, restart and degraded dependencies. |
| Authorized source ingestion and provenance | Europe PMC supplies open-access JATS. Uploaded XML takes priority over a companion PDF. The parser reports file, section, page, table and cell locators when present. | Check XML identity before caching. Record full-text coverage and provider failures. Compare PDF and JATS locators and figures with fixture truth. |
| Multimodal Gemini extraction | Phase 1 gates source sharing and validates inline raster images and returned evidence keys. Text proposals need a matching source passage, and image labels require review. | Verify saved consent, no call for an unauthorized mode, exact quote and number matching, and safe provider failure. Record usage where available. |
| Experimental measurement schema | Readings retain original units, comparator, uncertainty, conditions, data kind and review state. | Check decimal precision, intervals, scientific notation, missing cells, inequality and ambiguous layout. |
| Persistent jobs, cancellation, retries and cache | Scientific jobs use revision-checked transitions, content digests, private originals and lease recovery. | Test concurrent duplicate submissions, cancellation during processing, controlled restart and expired leases in PostgreSQL as well as SQLite. |
| RDKit and compound sources | The processor validates SMILES and renders deterministic SVG. Express reuses PubChem and the existing ChEMBL identity lookup. | Compare hand-checked formulas, stereochemistry, descriptors, malformed structures and repeat runs. |
| Scientific Report and exports | Existing tabs combine source text, figures, numeric observations, graphs and original-file views. | Verify project association, reopening, JSON and CSV provenance, review updates and selectable graph evidence. |
| Deployment, security and compatibility | Local SQLite is the default. The Supabase migration limits the scientific job table to the server role. Existing project tokens scope application operations. | Run both migrations against isolated Supabase PostgreSQL. Test app-level scope over the real REST gateway and denial for browser roles. |

The initial Europe PMC probes connected over TLS but received no HTTP response before the deadline for full text and metadata. The current code uses the same delay for both attempts and keeps a separate positive byte cache only for small articles. Add bounded exponential backoff for the Europe PMC origin, respect usable Retry-After values, share in-flight lookups, and cache only valid matching articles within count and byte limits. A provider failure must carry its cause, attempted coverage and retryability. Crossref remains available when its independent request succeeds.

## Architecture

1. Stabilize and verify the existing branch first. Create a separate intelligence feature branch from that baseline.
2. Use one deterministic query planner with explicit source criteria, controlled synonym expansion and a small recorded set of public metadata searches. Reuse discovery’s deduplication, provider bounds and provenance.
3. Run intelligence analysis as a new type in the existing scientific job runner. Read completed report inputs and locally extracted evidence from the same workspace and project. Keep relevance scores separate from study design, reported methods and screening decisions.
4. Combine local keyword ranking with vector ranking. Use native Gemini embeddings in bounded batches only after approval to send the query and public titles/abstracts. Keep private passages local. Use a deterministic concept and term-vector fallback in SQLite. Identify the retrieval mode in the result.
5. Build candidate statements from exact supplied passages and validated measurements. Keep reporting gaps conditional on the assessed material. Numerical checks compare original observations after conservative dimension-preserving conversion. Require matching design and explicit matching study conditions before flagging conflicting reported intervals. The analysis never pools studies.
6. Frame hypotheses and roadmaps as proposed secondary-data and literature work, with a falsifiable comparison, eligibility criteria and measurable evaluation criteria.

## API contracts

These routes live under `/api/scientific` and use the existing workspace token and project selection.

| Route | Behavior |
| --- | --- |
| `POST /intelligence/plan` | Validate a question, optional outcome and screening criteria. Return the normalized plan and expanded queries. This preview takes no provider action. |
| `POST /jobs/:reportId/intelligence` | Build from a completed report in the current workspace and project. Accept the plan inputs and explicit Gemini sharing mode. Return a durable job handle. |
| `GET /jobs/:reportId/intelligence` | List the report’s recorded intelligence runs. |
| `GET /jobs/:id` | Return the intelligence result using the existing job detail contract. Include provider activity, study records, exact evidence, assessments, measurements, proposed work and usage. |
| `PATCH /jobs/:id/screening/:studyId` | Append a manual inclusion, exclusion or review decision with a reason. Retain the automated decision. |
| `PATCH /jobs/:id/claims/:claimId` | Mark a claim as checked or rejected against its supplied evidence. Existing measurement review routes remain available. |

Existing cancel, retry and file endpoints keep their shapes. Retrying an external embedding job requires fresh consent. Completed snapshot output and manual decisions remain traceable to the original run and source identity.

## Database changes

Extend the scientific jobs table with an intelligence kind, report association and a bounded provider usage ledger. Add the same fields to SQLite with additive migrations. Use a dedicated workspace- and project-scoped vector cache keyed by embedding configuration and content digest. The PostgreSQL migration enables pgvector and provides an invoker RPC for cosine ranking over the selected candidate IDs. Browser roles have no direct access. SQLite stores the same bounded vectors and calculates cosine ranking locally.

## Affected files

- `server/discovery.js` and the Europe PMC transport module handle bounded source retrieval and source activity.
- `server/scientific/` retains the Phase 1 pipeline, persistence and evidence validation. New intelligence modules house planning, retrieval, study assessment, unit comparison and report assembly.
- `server/ai.js` reuses the operator’s existing Gemini credential for validated embedding requests and reports usage without exposing the provider configuration.
- `supabase/migrations/`, local job schema and deployment guides cover staging verification and vector storage.
- `src/ScientificReport.jsx` and `src/ScientificReportViews.jsx` retain the shell and introduce a research intelligence panel for planning, screening and inspecting results.
- `scientific-service/tests/`, `fixtures/scientific/`, `tests/` and `scripts/` cover extraction accuracy, permission boundaries, retries, ranking, data provenance and end-to-end operation.

## Acceptance tests

| Check | Pass condition |
| --- | --- |
| Europe PMC | A timeout follows a bounded, recorded retry schedule. Valid XML is reused. Denied, malformed and mismatched documents are never reused. Partial searches still identify failed providers. |
| Phase 1 storage | Workspace B cannot read, cancel, retry or download workspace A’s jobs. PostgreSQL and SQLite both recover a lease, retain report associations, and reject stale revisions. |
| Scientific accuracy | Hand-labeled fixture cells, comparators, units, page/row evidence and missing-data flags match the declared ground truth. Benchmarks report precision, recall, numerical and citation accuracy separately, along with local elapsed time. |
| Retrieval | Synonyms produce bounded, inspectable queries. Keyword and vector ranks, provider coverage, cache hits, and screening reasons can be inspected. An unavailable Gemini connection uses the local ranking path. |
| Scientific reasoning | Missing values remain absent. Incompatible conditions block comparison. Potential conflicts retain both original findings. Study design, reported methodology and relevance remain distinct. |
| Verification and reporting | Manual decisions survive reopen. The report links every claim and observation to its evidence, marks proposals as future work, and shows observed versus estimated provider usage. |
| Regression | Run the full Node and Python suites, worker integration, staging checks and production build. Verify the report on desktop and at a mobile breakpoint. |

Later phases cover advanced optical chemical recognition, automated meta-analysis and knowledge graphs. [Supabase pgvector](https://supabase.com/docs/guides/database/extensions/pgvector), [Gemini embedding API](https://ai.google.dev/gemini-api/docs/embeddings), [Europe PMC REST API](https://europepmc.org/RestfulWebService)
