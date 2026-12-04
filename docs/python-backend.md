# Python backend

FastAPI serves the existing React build and `/api`. A private Express service handles endpoints that still use the established JavaScript implementations. The existing scientific processor runs separately, so document parsing and RDKit calculations retain their process boundary. This branch uses the Phase 3 contracts and data formats described in the [migration matrix](python-backend-migration-matrix.md).

## API ownership

| Endpoint | Runtime and contract |
| --- | --- |
| `GET /healthz` | FastAPI liveness. Confirms the Python process is serving. |
| `GET /api/health`, `GET /api/config` | FastAPI reports public status and the configured workspace storage mode. |
| `GET /api/records/{collection}`, `GET/PUT/DELETE /api/records/{collection}/{id}` | FastAPI preserves record IDs, timestamps and serialized workspace data. Send `X-Workspace-Token`. Record IDs such as DOIs with slashes must be URL encoded. |
| `/api/library`, `/api/drafts`, `/api/history`, `POST /api/project-items/{collection}/{id}` | FastAPI provides the existing library, draft, history and project membership operations. A write can pass `X-Research-Project`. Explicit attachment takes a JSON `projectId`. |
| `POST /api/scientific/intelligence/plan` | FastAPI returns `plan` with the scoped question, search queries, expansions and screening criteria. An optional project header must refer to an owned project. |
| `/api/ai/*` | Express checks the public task, inputs and private-source consent, compiles the prompt and verifies the resulting task artifact and citation identifiers. Python calls the configured provider and validates exact supporting excerpts for `/api/ai/evidence`. |
| `/api/scientific/*` | Express handles admission, job status, files, cancellation, reports and review mutations. A persistent Python worker executes and recovers molecule jobs. Python ranks research intelligence candidates using BM25, local concepts and optional semantic embeddings. The scientific processor handles supported source extraction, figures and molecular calculations. |
| Remaining `/api/*` | The gateway preserves the existing browser contract through Express, including streamed downloads, cookies and OAuth redirects. |

The bearer-authenticated internal endpoints are `POST /internal/v1/ai`, `/internal/v1/evidence`, `/internal/v1/rank` and `/internal/v1/europe-pmc`. They accept bounded JSON packets. Provider destinations and credentials come from server settings. Express uses Python's Europe PMC transport for multi-source discovery and open-access JATS retrieval. The existing discovery layer verifies identity and access, deduplicates results and caches validated documents. OpenAPI and interactive documentation are disabled on the public deployment.

## Local development

```sh
npm ci
test -e .env.local || cp .env.example .env.local
python3.13 -m venv backend/.venv
backend/.venv/bin/pip install -r backend/requirements.txt
npm run dev
```

Open [scrapeTx on port 5173](http://127.0.0.1:5173). The launcher starts FastAPI on port 5180 and Express privately on port 5181. The launcher generates its internal credential when the variable is empty. It reads existing `.env` and `.env.local` using the same precedence as the Express app. Existing process environment values take priority, then `.env`, then `.env.local`.

For Scientific Report and RDKit without Docker, install the optional scientific environment and start it with the launcher.

```sh
python3.13 -m venv scientific-service/.venv
scientific-service/.venv/bin/pip install -r scientific-service/requirements-full.txt
SCRAPETX_RUN_SCIENCE=1 npm run dev
```

To serve the compiled UI and API together, run `npm run build && npm start`. Set `SCRAPETX_RUN_SCIENCE=1` on the launch command to include the processor, or reuse a configured private processor. The local launcher runs one process per application service and stops its children when interrupted.

## Docker

The Compose stack publishes only FastAPI. Its default endpoint is port 5180 on loopback. Express and the scientific processor stay on the Compose network. For a deployment, route the external HTTPS origin to FastAPI and set `APP_ORIGIN` to match. Provide the internal backend and scientific credentials through private runtime settings. Keep the container volume persistent alongside the chosen Supabase environment.

For a fresh configuration, set `SCRAPETX_INTERNAL_TOKEN` and `SCIENTIFIC_SERVICE_TOKEN` in your private `.env.local`. Generate each independently with `openssl rand -hex 32`. The Compose file uses `.env.example` as its runtime environment unless `SCRAPETX_RUNTIME_ENV` specifies your private config file.

```sh
SCRAPETX_RUNTIME_ENV=.env.local docker compose --env-file .env.local up --build --wait
```

The named volume defaults to `scrapetx_workspace`. Set `SCRAPETX_DATA_VOLUME` to reuse an existing Docker volume, or `SCRAPETX_DATA_MOUNT=./.data` to reuse the checkout's local directory. Any bind mount must be writable by the container runtime user (UID 1000). Back up the directory before switching runtimes and stop the old runtime before attaching the same data. The gateway health check uses `/healthz`; Compose also checks the private service and processor. For an end-to-end check, open a project and process an authorized fixture in [Scientific Report](scientific-processing.md).

### Configuration

| Variable | Purpose |
| --- | --- |
| `HOST`, `PORT` | Local FastAPI bind address and port. Defaults `127.0.0.1` and `5180`. Compose uses a fixed internal port. |
| `APP_ORIGIN` | External UI/API origin. Set the exact HTTPS origin in deployment. |
| `TRUST_PROXY`, `FORWARDED_ALLOW_IPS` | Default direct peer handling. Set `TRUST_PROXY=1` and list the controlled proxy IP addresses or subnets when the proxy overrides forwarded headers. |
| `SCRAPETX_LEGACY_PORT`, `SCRAPETX_VITE_PORT` | Local private Express and development UI ports. Defaults `5181` and `5173`. |
| `SCRAPETX_PYTHON`, `SCIENTIFIC_PYTHON` | Local interpreter overrides. Defaults to the interpreter in each service's `.venv`. |
| `SCRAPETX_RUN_SCIENCE`, `SCRAPETX_SCIENTIFIC_PORT` | Local launcher opt-in and optional port for the separate processor. Defaults `0` and `8787`. |
| `SCRAPETX_INTERNAL_TOKEN` | Server-only shared backend credential. Required by Compose. Use 32–128 letters, digits, dashes or underscores. |
| `SCRAPETX_LEGACY_URL`, `SCRAPETX_PYTHON_URL`, `SCRAPETX_LEGACY_PRIVATE` | Private gateway addresses and compatibility authentication. The launcher and Compose set these together. |
| `SCRAPETX_PYTHON_MOLECULES` | Job owner switch. The launcher and Compose set it on both services. Standalone Express owns these jobs when the flag is absent or `0`. |
| `SCRAPETX_RUNTIME_ENV`, `SCRAPETX_BIND`, `SCRAPETX_PORT` | Compose runtime configuration file, published IP and published port. The bind defaults to loopback. |
| `SCRAPETX_DATA_VOLUME`, `SCRAPETX_DATA_MOUNT` | Compose volume name or explicit host bind path. Both application services share the same data. |
| `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` | Optional managed workspace origin and publishable PostgREST key. Empty uses the local workspace database. |
| `SCIENTIFIC_STORAGE`, `SCIENTIFIC_SUPABASE_SECRET_KEY`, `SCIENTIFIC_DATA_DIR` | Scientific storage mode, server-only Supabase key for `supabase`, and optional filesystem root for scientific data. The default root is `.data/scientific`. Keep overrides within a persistent mount. |
| `SCIENTIFIC_SERVICE_URL`, `SCIENTIFIC_SERVICE_TOKEN` | Private processor origin and shared credential. The local launcher can supply both when it manages the processor. |
| `AI_PROVIDER`, `AI_MODEL`, `AI_API_KEY`, `AI_BASE_URL`, `AI_FALLBACK_MODEL` | Existing provider and model settings. Google mode uses the configured Gemini JSON REST endpoint. Compatible mode uses the configured API base. Google fallback is optional and shares the three-attempt generation budget. |
| `SCIENTIFIC_EMBEDDING_MODEL`, `SCIENTIFIC_EMBEDDING_USD_PER_MTOK`, `SCIENTIFIC_AI_INPUT_USD_PER_MTOK`, `SCIENTIFIC_AI_OUTPUT_USD_PER_MTOK` | Optional semantic model and operator-entered token rates. Report receipts label estimates and any missing pricing input. |

Existing connector, docking, image generation and optional recognition settings still apply. [Connector setup](connections-and-verification.md) · [Docking setup](docking.md) · [Figure Intelligence setup](scientific-vision.md)

## Database and storage

Python opens the existing `.data/zntx.db` workspace database. The scientific database and local vector cache retain their files under `.data/scientific` by default. On Supabase, the workspace adapter forwards the browser capability and publishable key so the existing row-level security policy applies. The scientific job and vector adapters use server-only PostgREST credentials, workspace and project scope, and revision checks on job updates. Python and Express read the same job IDs, project links, and result versions. Original documents, generated local assets, and the connector vault still need the existing private filesystem and backup policy.

This branch requires no new SQL. New installations apply the repository's four existing migrations in timestamp order. The verification used a disposable local Supabase stack with the vector extension and scoped vector RPC. [Workspace records](../supabase/migrations/20261016095044_research_workspaces.sql) · [Scientific jobs](../supabase/migrations/20261203074735_scientific_processing_jobs.sql) · [Vectors and research intelligence](../supabase/migrations/20261203132627_scientific_research_intelligence.sql) · [Figures](../supabase/migrations/20261203150947_scientific_figure_intelligence.sql)

## Verification

```sh
npm test
backend/.venv/bin/python -m unittest discover -s backend/tests -v
(cd scientific-service && .venv/bin/python -m unittest discover -s tests -v)
npm run build
npm run verify:production
BACKEND_TEST_PYTHON=1 npm run verify:production
npm run verify:backend
BACKEND_TEST_PYTHON=1 npm run verify:scientific
BACKEND_TEST_PYTHON=1 SCIENTIFIC_STAGING_DIR=/path/to/disposable-supabase npm run verify:scientific
(cd scientific-service && .venv/bin/python benchmark.py)
node scripts/benchmark-intelligence.mjs
node scripts/benchmark-figure-digitization.mjs
```

The migration passed 284 Node tests, 14 backend Python unit tests, 13 scientific Python tests and a separate Python pgvector integration test against the isolated stack. Both production entry points passed the launch smoke checks. Integration tests exercised shared identifiers and bidirectional record edits, project scope, direct private service denial, foreign-origin rejection, citation recovery, exact-passage matching, provider cancellation, private-document consent, real Office archive contents, and scientific job lease recovery on SQLite and Supabase. The Docker browser test created a project, extracted eight observations from the JATS and CSV fixtures, opened a plotted value's exact CSV row, and reopened the report at 390 px with no page overflow.

The synthetic parser benchmark matched 16 of 16 readings, exact numeric values and source locators, and handled all four expected missing values. The retrieval fixture found three relevant papers in the first three results, classified six of six study designs, and anchored all 13 tested claim passages. Python and Express produced the same ranking scores and the Python cache reused all seven local vectors on the second run. Graph digitization measured a mean absolute vertical error of 0.001674 °C on the 11-point NASA GISTEMP fixture. These scientific benchmarks made zero external calls and incurred zero provider cost. They measure fixture behavior.

A separate live provider check used only synthetic public text. The configured Gemini endpoint returned a complete text response in 5.6 seconds, reporting 15 input and 19 output tokens. The Europe PMC search timed out on its first two attempts and returned HTTP 200 within the shared deadline on the third. Multimodal provider request validation, error cases, and embedding reuse used transport fixtures. Live checks did not send uploaded or private documents.

### Local performance comparison

`npm run verify:backend` compares the direct Express rollback path with the Python entry point using the same seeded SQLite data and requests. One macOS run sampled 48 warmed requests per route. Times are milliseconds. RSS is the sum of app processes after these calls and excludes the separately running scientific processor in either configuration.

| Workload | Direct Express p50 / p95 | FastAPI p50 / p95 |
| --- | ---: | ---: |
| Health, serial | 1.48 / 1.55 | 1.55 / 1.63 |
| Saved record, 8 concurrent | 1.86 / 2.22 | 3.41 / 3.79 |
| Scientific query plan, 8 concurrent | 1.90 / 2.49 | 2.48 / 3.16 |
| App RSS after the run | 143 MiB | 201 MiB including Express |

The hybrid runtime uses more memory and local timings were higher in this run. These measurements exclude WAN latency, remote model generation, and the scientific subprocess. The backend tests separately verify bounded citation retries, no provider call for refused consent, and reuse of public embeddings within a project.

## Remaining JavaScript services

| Service | Reason it stays behind the compatibility boundary |
| --- | --- |
| Public AI task compiler, artifact and citation-ID validation | Public tasks have established schemas, consent, response recovery and citation rules. Python owns the actual provider connections and exact-passage validation. |
| Paper aggregation, PubMed, Crossref, OpenAlex, arXiv, PubChem, ChEMBL and remaining providers | Existing metadata, permissions, source-specific fallback, deduplication and normalization stay in use. Python handles the discovery and JATS Europe PMC requests. |
| Study screening, measurement normalization, methodology comparisons, limitations, gaps and hypotheses | Existing report logic uses Python ranking and the persisted source evidence. Its classification, uncertainty and proposal contracts are retained. |
| Most scientific workers, report assembly and private files | Python owns molecule execution, leases and recovery. Express still manages job admission and executes document, report, figure and intelligence jobs through the verified scientific-service boundaries. |
| Research watches, source verification, public PDFs, docking and native process orchestration | Current provider, process lifecycle and authorized-download contracts remain active. |
| OAuth, Zotero, Mendeley, SerpAPI, MCP, credential vault and images | The compatibility implementation preserves the existing scope checks, credential encryption, redirects and connector handling. |
| DOCX/PPTX exports and existing CSV/JSON paths | Express retains its Office builders. Browser exports continue using the existing shared formats. |

Run one FastAPI and one compatibility instance against the shared records and filesystem. In-process request limits and cloud workspace write locks are scoped to an instance. Multi-instance deployments need shared controls and shared private file storage. The capability model is for existing personal research workspaces. Native passage matching confirms the returned quote is present in supplied text. Qualified interpretation and broader scientific accuracy still depend on the evidence and review.

## Rollback

The verified pre-migration revision is `87690b7318b8ef2b7521801ce3a05a3bf3c2900a`. For a local runtime rollback, stop the Python launcher and use `npm run dev:legacy` or `npm run start:legacy` from this branch. Keep the same browser origin, `SUPABASE_*` settings and data directory. Clear any externally supplied private-bridge and Python-worker settings so standalone Express owns the existing jobs. Run the existing private scientific processor when using Scientific Report. Pending jobs reopen from their existing records; a stopped running job may need to reach lease expiry before it can be retried.

For Docker rollback, stop the Compose stack without removing volumes. Build the root Dockerfile and mount the same volume at `/app/.data`. Preserve the origin, deployment configuration, and private scientific processor connection. No schema downgrade or data copy is required for this rollback. The older revision can also be built in a separate checkout while keeping the original worktree and database intact.
