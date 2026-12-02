# Scientific processing foundation

## Repository gaps

| Existing path | Current behavior | Phase 1 change |
| --- | --- | --- |
| `server/discovery.js` | Retrieves Europe PMC full text and flattens JATS into passages for the writing workflow. | Reuse the bounded, publisher-authorized XML retrieval. Send the original XML to the scientific parser and retain section, table, row and figure locators. |
| `src/PdfWorkspace.jsx` | Browser PDF.js text search, page citations and text export. | Add a handoff to Scientific Report for layout-aware extraction. Require an explicit opt-in for existing AI actions on uploaded PDF excerpts. |
| `src/research-workflow.js`, `src/ResearchWorkflow.jsx`, `src/ResearchTable.jsx` | Source-bound paper and slide drafts, transient abortable operations and abstract-based comparison cells. | Offer a handoff to structured data without changing draft citation IDs, comparison cells or export formats. |
| `server/ai.js`, `shared/claim-evidence.js` | Gemini text and JSON schemas, bounded responses and exact passage matching. | Reuse the private Gemini adapter for consented schema output. Require source-key and verbatim text matches for proposed measurements. Display image-only observations for review. |
| `server/biomedical.js`, `src/PharmaHub.jsx` | PubChem records and ChEMBL enrichment, with source URLs. | Reuse the existing compound lookup and its cache. Calculate descriptors from a validated structure in RDKit and link back to the input record. |
| `server/storage.js`, existing Supabase migration | Token-hashed generic records with permissive per-workspace edits and a 1 MiB record limit. | Add a dedicated SQLite or server-only Postgres job store with revision-checked transitions. Use the same browser capability and validate project ownership at the API. |
| `server/exports.js` | DOCX and PPTX exports based on existing research models. | Preserve those contracts and add separate Scientific Report CSV and JSON exports. |
| `src/App.jsx`, `src/brand-theme.css` | Each link paints its own active background. | Add one moving selection indicator with stretch and settle motion, keyboard focus and reduced-motion handling. |

## Proposed contracts

All browser calls use the existing `X-Workspace-Token`. The optional `X-Research-Project` selects a project within that workspace.

| Endpoint under `/api/scientific` | Request and result |
| --- | --- |
| `GET /status` | Processing capabilities and input limits. |
| `POST /documents` | A bounded upload bundle with `authorized: true` and named base64 files, or `{pmcid}` for Europe PMC open-access JATS. Returns a job handle. |
| `POST /molecules` | SMILES with an optional label, or a PubChem CID and the original compound lookup query. Returns a job handle. |
| `POST /reports` | Completed document and optional molecule IDs in the selected project. Optional AI modes explicitly authorize selected text excerpts or text and extracted figures for this job. Returns a job handle. |
| `GET /jobs`, `GET /jobs/:id` | Job summaries and scoped detail. Detailed output contains immutable source locators, normalized observations and report references. |
| `POST /jobs/:id/cancel`, `POST /jobs/:id/retry` | Durable status transitions, with a bounded attempt count. |
| `PATCH /jobs/:id/measurements/:measurementId` | Record a human source check or rejection. The extraction and original evidence stay attached to the same observation. |
| `GET /jobs/:id/files/:fileId` | Workspace-protected original file, figure image or generated molecular rendering. |
| Private FastAPI `GET /v1/health`, `POST /v1/extract`, `POST /v1/molecule` | Authenticated, bounded calls from Express. CPU parsing runs in deadline-limited subprocesses. |

Each measurement carries the original value lexeme and unit, a numeric value where unambiguous, comparator, reported uncertainty, explicit study conditions, data kind, extraction method and verification status. Evidence identifies the document hash and file, JATS anchor or PDF page and bounding box, and table row/cell when present. Ambiguous readings appear for review. Graphs group matched scalar observations by metric, original unit, data kind and recorded conditions, with a source link on each point.

## Persistence and migration

Add `zntx_scientific_jobs` with composite ownership key `(workspace_hash, id)`, a project index and an index for queued work. The same columns and conditional updates are implemented in local SQLite. Supabase grants the new table only to the server role and enables RLS. Existing records, policies and API keys keep their current scope. Upload originals use a private persistent application volume. Job output, review state and generated files are bounded. Cache keys are salted by project scope, input digests, extraction version and AI configuration where applicable.

Jobs commit status and progress as work advances. Expired leases become retryable failures after a crash. A conditional write prevents a late completion from overwriting a cancellation. Previously completed identical jobs provide cache hits without another parser or model call.

## Implementation stages

1. Build and test the FastAPI service, secure file readers, source locators, measurement normalization and deterministic RDKit rendering.
2. Implement job persistence and migrations, authorization, bounded ingestion, replay and cancellation. Connect public-source retrieval, chemistry and consented Gemini extraction.
3. Add the Scientific Report route, evidence and graph interactions, report exports, existing-tool entry points and sidebar motion.
4. Run parser fixtures, API integration and regression tests, PostgreSQL migration checks, the production build and browser checks. Document startup, limits and deployment.

Advanced chemical optical recognition, automated meta-analysis, graph digitization and knowledge graphs are outside this phase. Sources: [Raveno reference](https://demo.codeandchill.store/raveno/#/overview), [Gemini image inputs](https://ai.google.dev/gemini-api/docs/image-understanding), [Gemini structured output](https://ai.google.dev/gemini-api/docs/structured-output), [Supabase Data API security](https://supabase.com/docs/guides/api/securing-your-api), [RDKit documentation](https://www.rdkit.org/docs/GettingStartedInPython.html).
