# Scientific research sessions

Choose a project and open **Scientific Report → Research sessions**. A completed report also has a **Start research session** shortcut. Enter a research question and select a completed report or processed documents. Optional inputs include saved screening decisions, figures, calculations, molecular structures, graph versions and independently reviewed laboratory observations. Preview the plan, check its access and budget, and approve it. Reopen sessions from project history to inspect evidence, record a review or download JSON, Markdown or Word.

## Implementation

| Area | Behavior |
| --- | --- |
| Planning | Classifies literature, comparison, methodology, numerical and claim-check questions. The existing query planner expands recognized terminology. A typed, ordered dependency graph selects explicit tools. The approval digest covers the input, project, relevant lab identity, artifact revisions, engine and provider configuration. |
| Scientific tools | Consumes Phase 1–6 results through their existing interfaces. A requested descriptive calculation runs in the existing Python statistics engine. Older molecular records can derive a validated exact InChIKey from their saved SMILES using the private RDKit service. Figure evidence and human-assisted digitizations retain their distinct provenance. |
| Retrieval | Reuses BM25, local concept vectors and scoped pgvector. Matches DOI, PMID, PMCID, full InChIKey, PubChem CID and validated ChEMBL identifiers. Local ranking incorporates reviewed screening and explicit metadata filters. Separately approved public searches can use Gemini embeddings or a constrained public-source rerank. |
| Evidence and critique | Keeps document and dataset locations, original units, evidence kinds and revision hashes. Matches exact passages or exact recorded metric, number and unit combinations. Flags absence of source evidence, opposing graph records, reporting gaps, and incompatible units or conditions. A bounded output audit keeps valid references. Follow-up tasks stay proposed. |
| History and exports | Persists progress and completed steps. A running provider step is reserved durably before the first outside call. Cancellation or a restart can replay completed local checkpoints. A reserved outside step with an unknown outcome is skipped on resume and shown as unconfirmed usage. Human reviews record an optimistic revision and do not change source verification. |
| Research memory | Uses completed artifacts in the current project. Laboratory sessions require an active lab identity and the exact independently approved experiment revision. Corrections to an experiment require a fresh independent review before new sessions can consume them. Old saved sessions retain the cited reviewed revision as a historical snapshot. |

The session worker runs in FastAPI. React makes scoped requests and displays the plan and receipts. Private Express retains its existing compatibility endpoints, including the Word renderer. The separate Python scientific processor performs extraction, chemistry, vision and statistical computations. Read the [architecture plan](advanced-scientific-intelligence-design.md) and [Python service guide](python-backend.md).

## API contract

The routes below are under `/api/research-sessions/{project}`. Send the private browser capability in `X-Workspace-Token` and the matching project in `X-Research-Project`. Send `X-Lab-Token` when selecting or reopening records scoped to a lab actor. Treat all three as access credentials where applicable.

| Method and path | Request and result |
| --- | --- |
| `GET /context` | Available reports, documents, molecules, enabled model capabilities and independently reviewed lab choices. |
| `GET /context/{report}` | Completed screening and figure jobs, saved statistics, active datasets, graph versions and snapshots for the specified report. |
| `POST /plan` | A `question` and at least one of `reportId`, `documentIds`, `artifacts` or `publicQuery`. Supports `criteria`, `claims`, `calculation`, `modelMode`, `toolBudget` and `tokenBudget`. Returns `plan.id`, pinned inputs, dependencies, provider scope and limits. Planning uses saved records and makes zero external requests. |
| `POST /` | The original `request` and `approvePlan` digest. For outside calls also send `authorizeExternal: true`. A new run returns 202. An identical authorized run returns its existing ID with `reused: true`. |
| `GET /` and `GET /{id}` | Scoped history or a single session with progress, attempts, costs and output. |
| `POST /{id}/cancel` | Stops a queued or running session and preserves its last accepted checkpoint. |
| `POST /{id}/resume` | Supply the original `approvePlan` and reconfirm `authorizeExternal` as applicable. A changed plan or provider configuration requires a new preview. |
| `POST /{id}/review` | Current `revision`, a `decision` of `accepted-for-review` or `changes-requested`, and a `note`. A stale update returns 409. |
| `GET /{id}/export/{json,md,docx}` | Download a completed result with method, identifiers and source locations. Exported quotations require an eligible redistribution license. |
| `DELETE /{id}` | Deletes a completed, failed or paused session. Its original project artifacts retain their own controls and history. |

Artifact kinds are `screening`, `molecule`, `figure`, `analysis`, `graph`, `snapshot` and `lab`. A snapshot also takes its graph version as `parentId`. A lab record takes its exact `revision`. Report-owned artifacts require their owning report. An optional calculation takes the ID of an active uploaded dataset, a column name and the original unit when available. A claim takes `text`, an optional `sourceId`, and both `value` and `unit` for a numerical check. Use the original metric name with the numeric value and unit.

## Configuration and operation

Use the existing [development setup](python-backend.md#local-development) or [Docker setup](python-backend.md#docker). A local run uses SQLite unless configured for Supabase. Research sessions need the native Python science routes. The optional Gemini modes are **Public semantic retrieval** and **Public AI reranking**. The research question, files, saved evidence and lab data stay inside the workspace. Enter the outgoing public search query separately and approve its derived queries before running. Public titles and excerpts are untrusted ranking inputs. Gemini can select only supplied source IDs in the rerank path.

| Setting | Use |
| --- | --- |
| `SCRAPETX_PYTHON_SCIENCE=1`, `SCRAPETX_RESEARCH_SESSIONS=1` | Enables native scientific routes and the session worker. |
| `SCIENTIFIC_SERVICE_URL`, `SCIENTIFIC_SERVICE_TOKEN`, `SCRAPETX_INTERNAL_TOKEN` | Private processing and compatibility service authentication. Compose sets the internal URLs. Keep both random secrets server-side. |
| `SCIENTIFIC_STORAGE`, `SCIENTIFIC_DATA_DIR` | Use `sqlite` for local development and mount the scientific data directory persistently. |
| `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SCIENTIFIC_SUPABASE_SECRET_KEY` | Existing workspace connection settings for Supabase. Use `SCIENTIFIC_STORAGE=supabase` and keep the scientific key on the gateway. |
| `AI_PROVIDER=google`, `AI_API_KEY`, `AI_MODEL` | Existing optional Gemini adapter. Text generation, scientific extraction and multimodal interpretation use the existing specialized workflows and consent screens. |
| `SCIENTIFIC_EMBEDDING_MODEL` | Optional embedding model override. A changed embedding identity invalidates old semantic cache keys. |
| `SCIENTIFIC_EMBEDDING_USD_PER_MTOK`, `SCIENTIFIC_AI_INPUT_USD_PER_MTOK`, `SCIENTIFIC_AI_OUTPUT_USD_PER_MTOK` | Optional operator-maintained USD prices per million tokens. Estimates are shown only where the required rate and usage data are available. Interrupted provider work can incur an unknown charge. |

There is one session worker per gateway process. Each attempt has a two-minute processing limit and each session has up to three attempts. Plans allow at most 14 tool executions, two public query variants, three transport attempts per public query and one optional Gemini request. Evidence is bounded to 52 rows before ranking. Public embedding caches use workspace and project namespaces. Private concept ranking runs in memory. Completed, paused and failed sessions expire after 30 days, with hourly cleanup. Download outputs needed beyond retention. Models and prices are snapshotted in the approved plan.

The [migration](../supabase/migrations/20261205110049_scientific_research_sessions.sql) is additive and creates a separate RLS-enabled table. Only the service role can read or mutate it through PostgREST. The migration was applied to a disposable local Supabase stack. SQLite uses `research.sqlite` with the same revision and lease semantics. The app stores selected evidence excerpts, locators and the approved plan in the session, so deleting an earlier source cannot retroactively remove it from a previously exported or retained report.

### Rollback

Set `SCRAPETX_RESEARCH_SESSIONS=0` in the runtime environment and restart the gateway. Existing Phase 1–6 routes continue under FastAPI and the private Express adapters. Keep the table or SQLite file for retained sessions. Re-enable the flag to reopen them. For a full application rollback, follow the existing [gateway rollback](python-backend.md#rollback) with an approved database and file backup. Export important sessions before retiring this engine version.

## Reproducible validation

```sh
npm test
backend/.venv/bin/python -m unittest discover -s backend/tests -v
(cd scientific-service && .venv/bin/python -m unittest discover -s tests -v)
npm run build
BACKEND_TEST_PYTHON=1 npm run verify:production
BACKEND_TEST_PYTHON=1 SCIENTIFIC_VERIFY_RESEARCH=1 npm run verify:scientific
BACKEND_TEST_PYTHON=1 SCIENTIFIC_VERIFY_RESEARCH=1 SCIENTIFIC_STAGING_DIR=/path/to/disposable-local-supabase npm run verify:scientific
backend/.venv/bin/python -m backend.app.research.evaluation evaluate fixtures/scientific/research/synthetic-v1.json
backend/.venv/bin/python -m backend.app.research.evaluation evaluate fixtures/scientific/research/public-reference-v1.json
(cd scientific-service && .venv/bin/python benchmark.py && .venv/bin/python benchmark_statistics.py)
```

For an isolated Supabase run, copy the repository migrations to a separately named local CLI work directory, choose unused loopback ports, and start that local stack. The integration harness refuses hosted URLs. Both backends verify project scope, independent lab review and revocation, concurrent submission deduplication, saved-session reopening, actual Office exports and deletion. The gateway unit suite also exercises provider failure, invalid IDs, caching, cancellation and interrupted external work with controlled responses.

| Check | Observed result |
| --- | --- |
| Tests and startup | 286 Node tests, 71 Python gateway unit tests and 25 scientific service unit tests passed. The scoped pgvector test passed separately. Production build, both entry-point smoke tests, and all three Docker services passed. |
| Browser workflows | Desktop and 375-pixel mobile exercised the existing project and report, approval, exact verification of 0.24 AU, a linked original table location, authorized source access, saving and reopening the review, and a Markdown download. |
| Synthetic evaluation | 17/17 cases matched their reviewed fixture expectations. Correctly withheld claims with a missing citation, changed number or unit, unsupported causation, or removed negation. Detected opposing evidence and incompatible units. |
| Public-reference evaluation | 5/5 cases matched selected official metadata, including an exact DOI match, two distinct chemical identities and an unsupported claim correctly withheld. The three retrieval queries across both suites each returned the fixture's expected top source. Independent third-party review and broader coverage remain pending. [BMJ PRISMA report](https://www.bmj.com/content/372/bmj.n71) · [PubChem caffeine](https://pubchem.ncbi.nlm.nih.gov/compound/2519) · [PubChem caffeine-D3](https://pubchem.ncbi.nlm.nih.gov/compound/13001298) |
| Scientific fidelity | Structured extraction matched all 16 fixture values and locations and handled four known missing values. The statistics benchmark passed 32 reference checks with maximum absolute error of about `8.88e−15`. End-to-end sessions reproduced the illustrative inverse calibration estimate of approximately 2.5 mg/L and the independently approved 62% lab observation. |
| Existing optional vision | The local DECIMER benchmark matched 2/2 synthetic and 4/4 licensed-panel structures, including the synthetic stereocenter. Approximately 42–47 seconds per fixture including model startup. The sample and the published case have limited coverage. This supports keeping the existing specialized model for structure recognition. Phase 7 added no new models. [Figure ground truth and benchmark](scientific-vision.md#reproduce-verification) |

The evaluation program reports observed and expected results for each case, fixture hashes, latency, precision, recall and mean reciprocal rank where appropriate. Its deterministic fixtures made zero model calls. The end-to-end queue benchmark submits eight distinct document sessions in groups of four and reads completed output 32 times in groups of eight. It includes HTTP, queueing and persistence on the local test machine. All of these runs used zero model tokens and incurred zero external provider cost.

| Storage | Document session p50 / p95 | Saved result read p50 / p95 |
| --- | --- | --- |
| SQLite | 84.83 / 150.66 ms | 8.10 / 12.18 ms |
| Isolated Supabase/PostgREST | 165.70 / 246.83 ms | 18.55 / 25.71 ms |

All eight document sessions completed in both environments. Concurrent examples using a saved graph, figure or independently reviewed lab record finished in 92–346 ms. These are single-machine fixture timings.

## Approved evaluation and training examples

`backend/.venv/bin/python -m backend.app.research.evaluation manifest reviewed-examples.json --output new-artifact-directory` is an optional offline tool. Supply a version and an `examples` array. Each entry has an `id`, `kind`, `split`, `origin`, `sourceGroup`, `sourceUrl`, `sourceLicense`, `approved`, `reviewer`, `input` and `expected`. The supported kinds are correction, extraction, entity annotation, evidence QA, tool selection and classification. Use only individually approved public examples with explicit redistributable rights. The tool rejects private origin, missing approval, ineligible license declarations, signed URLs and source or payload reuse across train, validation and test splits. It writes deterministic JSONL and SHA-256 manifests. Curators verify attribution, licensing and consent before providing each example. There is no collection from workspace histories, third-party upload, training job or GPU infrastructure.

## Limits and release checks

- Exact support means the recorded passage or value was located. Paraphrases and causal interpretations require review. The methodology check covers gaps in the retrieved material. Proposed follow-up is a review agenda, with no experiment execution.
- Public discovery uses Europe PMC and may return indexed abstracts or metadata without full methods. Existing authorized input workflows retrieve and process full text. Research sessions read those processed artifacts and the saved results of figures, graph exploration, statistics and screening.
- Small fixture scores measure those tasks only. Larger independently reviewed retrieval, extraction, critique and planning datasets are still required before using a specialized retrieval model or claiming broader scientific accuracy. Local concept fusion and the existing approved embeddings remain the initial baselines.
- Live Gemini and external provider receipts require an approved public-input replay. Hosted schema rollout, staging against the production configuration and deployment are pending.
- Before release, refresh the container security assessment. The prior Bookworm scan identified unresolved high-severity findings in the Python and compatibility images. Validate HTTPS and trusted proxy settings, backup and restoration of Postgres and private files, Linux Vina provisioning, workload-specific resource limits, and the privacy and security review. [Prior container assessment](python-architecture-stabilization.md#dependency-audit)
