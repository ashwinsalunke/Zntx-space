# Python backend

FastAPI serves the React build and `/api`. It owns workspace records, public AI tasks, scientific job state, report assembly, docking scheduling, and SerpAPI connections. Private Express handles the retained endpoints and execution adapters. The scientific processor runs separately with the existing parsing, RDKit, and figure interfaces. New scientific algorithms belong in Python. [Phase 4 architecture and readiness report](python-architecture-stabilization.md) · [Migration matrix](python-backend-migration-matrix.md)

## API ownership

| Endpoint | Runtime and contract |
| --- | --- |
| `GET /healthz` | FastAPI liveness. Confirms the Python process is serving. |
| `GET /api/health`, `GET /api/config` | FastAPI reports public status and the configured workspace storage mode. |
| `GET /api/records/{collection}`, `GET/PUT/DELETE /api/records/{collection}/{id}` | FastAPI preserves record IDs, timestamps and serialized workspace data. Send `X-Workspace-Token`. Record IDs such as DOIs with slashes must be URL encoded. |
| `/api/library`, `/api/drafts`, `/api/history`, `POST /api/project-items/{collection}/{id}` | FastAPI provides the existing library, draft, history and project membership operations. A write can pass `X-Research-Project`. Explicit attachment takes a JSON `projectId`. |
| `POST /api/scientific/intelligence/plan` | FastAPI returns `plan` with the scoped question, search queries, expansions and screening criteria. An optional project header must refer to an owned project. |
| `/api/research-sessions/{project}` | FastAPI owns approved research plans, checkpointed execution, scoped evidence, review and export. [Research session API](advanced-scientific-intelligence.md#api-contract) |
| `GET /api/ai/status`, `POST /api/ai/generate`, `POST /api/ai/evidence` | FastAPI uses the shared task schemas to compile prompts, enforce consent, validate artifacts and allowed citation identifiers, match verbatim supporting excerpts, and call the configured provider. |
| `/api/scientific/status`, `/jobs`, `/jobs/{id}`, `/jobs/{id}/cancel`, `/jobs/{id}/retry`, `/molecules`, `/reports` under `/api/scientific` | FastAPI owns scoped persistence, progress, leases, cancellation, retries, molecule execution and report assembly. Other scientific endpoints retain the JavaScript intake, review and download routes. |
| `GET /api/docking/jobs`, `GET /api/docking/jobs/{id}`, `POST /api/docking/jobs/{id}/cancel` | FastAPI owns job state and runs the private Vina driver. The existing Express submission route validates and seals input, and the authorized result download routes stay in use. |
| `GET /api/connections/status`, `POST/DELETE /api/connections/serpapi`, `GET /api/google-search/search` | FastAPI uses the existing workspace credential vault and SerpAPI request and result formats. |
| Remaining `/api/*` | The gateway preserves the existing browser contract through Express, including streamed downloads, cookies and OAuth redirects. |

Private Python endpoints under `/internal/v1` use bearer authentication and bounded JSON. The compatibility adapters submit validated scientific jobs and post usage receipts on that boundary. Python waits for the authenticated Express worker before claiming delegated jobs. Express accepts one execution per scientific attempt, and Python consumes its bounded progress stream. For docking, the private adapter starts Vina once for a staged run claimed by the queue. Express also uses the Python Europe PMC transport for multi-source search and authorized JATS retrieval. Public OpenAPI and interactive documentation are disabled.

## Local development

```sh
npm ci
test -e .env.local || cp .env.example .env.local
python3.13 -m venv backend/.venv
backend/.venv/bin/python -m pip install --upgrade pip
backend/.venv/bin/pip install -r backend/requirements.txt
npm run dev
```

Open [scrapeTx on port 5173](http://127.0.0.1:5173). The launcher starts FastAPI on port 5180 and Express privately on port 5181. The launcher generates its internal credential when the variable is empty. It reads existing `.env` and `.env.local` using the same precedence as the Express app. Existing process environment values take priority, then `.env`, then `.env.local`.

For Scientific Report and RDKit without Docker, install the optional scientific environment and start it with the launcher.

```sh
python3.13 -m venv scientific-service/.venv
scientific-service/.venv/bin/python -m pip install --upgrade pip
scientific-service/.venv/bin/pip install -r scientific-service/requirements-full.txt
SCRAPETX_RUN_SCIENCE=1 npm run dev
```

To serve the compiled UI and API together, run `npm run build && npm start`. Set `SCRAPETX_RUN_SCIENCE=1` on the launch command to include the processor, or reuse a configured private processor. The local launcher runs one process per application service and stops its children when interrupted.

Scientific Report's Statistics tab uses that same private processor. The full scientific requirements include the numerical libraries. [Statistics setup and supported methods](scientific-statistics.md)

Scientific Report's Knowledge Graph tab uses Python-owned graph jobs, PostgreSQL or local SQLite, and existing research and document results. [Graph storage, API and supported inputs](scientific-knowledge-graph.md)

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
| `SCRAPETX_PYTHON_AI`, `SCRAPETX_PYTHON_CONNECTIONS` | Public AI and SerpAPI switches. Default `1`. Set either to `0` to use its existing JavaScript routes. |
| `SCRAPETX_PYTHON_SCIENCE`, `SCRAPETX_PYTHON_DOCKING` | Queue owner switches. The launcher and Compose set them on both app services and default to `1`. Set to `0` on both services for the respective rollback. |
| `SCRAPETX_PYTHON_MOLECULES` | Molecule-only worker switch when `SCRAPETX_PYTHON_SCIENCE=0`. The launcher enables it when a private processor is configured. Compose defaults to `1`. Set both scientific switches to `0` for full scientific rollback. |
| `SCRAPETX_RUNTIME_ENV`, `SCRAPETX_BIND`, `SCRAPETX_PORT` | Compose runtime configuration file, published IP and published port. The bind defaults to loopback. |
| `SCRAPETX_DATA_VOLUME`, `SCRAPETX_DATA_MOUNT` | Compose volume name or explicit host bind path. Both application services share the same data. |
| `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` | Optional managed workspace origin and publishable PostgREST key. Empty uses the local workspace database. |
| `SCIENTIFIC_STORAGE`, `SCIENTIFIC_SUPABASE_SECRET_KEY`, `SCIENTIFIC_DATA_DIR` | Scientific storage mode, server-only Supabase key for `supabase`, and optional filesystem root for scientific data. The default root is `.data/scientific`. Keep overrides within a persistent mount. |
| `SCIENTIFIC_SERVICE_URL`, `SCIENTIFIC_SERVICE_TOKEN` | Private processor origin and shared credential. The local launcher can supply both when it manages the processor. |
| `AI_PROVIDER`, `AI_MODEL`, `AI_API_KEY`, `AI_BASE_URL`, `AI_FALLBACK_MODEL` | Existing provider and model settings. Google mode uses the configured Gemini JSON REST endpoint. Compatible mode uses the configured API base. Google fallback is optional and shares the three-attempt generation budget. |
| `SCIENTIFIC_EMBEDDING_MODEL`, `SCIENTIFIC_EMBEDDING_USD_PER_MTOK`, `SCIENTIFIC_AI_INPUT_USD_PER_MTOK`, `SCIENTIFIC_AI_OUTPUT_USD_PER_MTOK` | Optional semantic model and operator-entered token rates. Report receipts label estimates and any missing pricing input. |

Existing connector, docking, image generation and optional recognition settings still apply. [Connector setup](connections-and-verification.md) · [Docking setup](docking.md) · [Figure Intelligence setup](scientific-vision.md)

## Database and storage

Python reads existing workspace records from `.data/zntx.db`. The scientific database and local vector cache retain their files under `.data/scientific` by default. Docking uses the existing database and run directories under `.data/docking`. Python and Express share the original connector vault and key. Back up both together with the originals and generated assets on the private volume. On Supabase, the workspace adapter forwards the browser capability and publishable key so the existing row-level security policy applies. Scientific job and vector adapters use server-only PostgREST credentials, workspace and project scope, and revision checks on job updates.

Apply the repository migrations in timestamp order. Phase 4 adds a server-only statistics artifacts table. The SQLite path creates `statistics.sqlite` under the existing scientific data directory. The statistics rollout was tested on a disposable local Supabase stack with the vector extension and scoped vector RPC. [Workspace records](../supabase/migrations/20261016095044_research_workspaces.sql) · [Scientific jobs](../supabase/migrations/20261203074735_scientific_processing_jobs.sql) · [Vectors and research intelligence](../supabase/migrations/20261203132627_scientific_research_intelligence.sql) · [Figures](../supabase/migrations/20261203150947_scientific_figure_intelligence.sql) · [Statistics](../supabase/migrations/20261204180139_scientific_statistics_artifacts.sql)

Phase 5 adds scoped graph tables and graph publication, review and removal procedures. The SQLite tables live in `jobs.sqlite` so a graph and its completed job can publish in one transaction. [Knowledge Graph migration](../supabase/migrations/20261205031037_scientific_knowledge_graph.sql)

Phase 7 stores checkpointed research sessions in a separate private table or `research.sqlite`. [Storage, release checks and rollback](advanced-scientific-intelligence.md#configuration-and-operation)

## Verification

The commands below reproduce the migration checks. The [architecture stabilization report](python-architecture-stabilization.md) records the current test and security results.

```sh
npm test
backend/.venv/bin/python -m unittest discover -s backend/tests -v
(cd scientific-service && .venv/bin/python -m unittest discover -s tests -v)
npm run build
npm run verify:production
BACKEND_TEST_PYTHON=1 npm run verify:production
npm run verify:backend
npm run verify:scientific
BACKEND_TEST_PYTHON=1 npm run verify:scientific
BACKEND_TEST_PYTHON=1 DOCKING_VERIFY_BINARY=/path/to/vina npm run verify:scientific
BACKEND_TEST_PYTHON=1 SCIENTIFIC_STAGING_DIR=/path/to/disposable-supabase npm run verify:scientific
npm run benchmark:backend
(cd scientific-service && .venv/bin/python benchmark.py)
node scripts/benchmark-intelligence.mjs
node scripts/benchmark-figure-digitization.mjs
```

| Check | Result |
| --- | --- |
| Baseline and suites | All 284 existing Node tests passed. Python passed 41 unit tests, including the existing 27, and a separate pgvector integration test on isolated Supabase. Both production entry points and the Vite build passed. |
| API and storage parity | The harness verified all 11 public AI task contracts, citation correction, exact passages, consent, cancellation, and actual DOCX and PPTX archives. Scientific verification passed on SQLite with either ingress and on isolated Supabase with FastAPI. It exercised job recovery, stale-write rejection, private roles, source links, export and reopening. |
| Concurrent jobs and docking | Docker handled 16 overlapping project reads with two independent document submissions, then assembled both reports. Each document preserved eight sourced measurements and denied the other workspace. A native macOS AutoDock Vina 1.2.7 run completed through the Python queue and produced a scoped CSV. A controlled driver fixture exercised cancellation. |
| Docker and browser | All three app services reached healthy under both the default and rollback switches. The browser created and reopened a report, followed a graph point to `calibration.csv` line 2, and validated a structure through Ketcher and RDKit. A 390-pixel viewport kept the reopened report within the page width. |

The hand-labeled extraction fixture matched all 16 numerical readings and source locators and all four expected missing values. The retrieval fixture found three relevant papers in the top three, classified all six study designs, and matched all 13 tested claim passages. The graph digitization benchmark recorded mean absolute vertical error of 0.001674 °C on the 11-point NASA GISTEMP fixture. The optional local CPU DECIMER installation matched exact InChIKeys for two synthetic structures and four published structures. The four published structures also matched in the separate manual crop check. These benchmarks used fixtures and made zero external AI calls. [Figure benchmarks and licensed fixtures](scientific-vision.md#reproduce-verification)

Provider compatibility used controlled responses. Live Gemini, SerpAPI and OAuth accounts were outside the release checks for this branch. The default Compose image includes the figure and graph workflow. DECIMER requires its separately configured recognition interpreter and approved model files. [Recognition setup](scientific-vision.md#cpu-first-setup)

### Local performance comparison

The earlier mixed-route smoke test reported 201 MiB for both hybrid app processes and 143 MiB for Express, with eight-way saved-record p95 of 3.79 ms and 2.22 ms respectively. The completion smoke test measured 170 vs 146 MiB and 3.33 vs 2.60 ms. These are independent runs across a mixed workload. The narrower benchmark below runs the checked-out code and `3b6d483` on the same machine and data.

`npm run benchmark:backend` runs direct Express, the archived `3b6d483` hybrid and the current hybrid. It alternates runtime order and samples 64 warmed loopback reads per concurrency level. RSS sums application processes after the test. The test excludes scientific workers, provider calls and network latency beyond loopback.

| Saved-record workload | Direct Express | `3b6d483` hybrid | Current hybrid |
| --- | ---: | ---: | ---: |
| One concurrent read, p50 / p95 | 1.77 / 2.12 ms | 2.21 / 2.72 ms | 1.95 / 2.60 ms |
| Eight concurrent reads, p50 / p95 | 2.24 / 2.80 ms | 3.80 / 4.48 ms | 3.03 / 4.62 ms |
| Sixteen concurrent reads, p50 / p95 | 2.52 / 4.87 ms | 5.12 / 6.34 ms | 3.89 / 5.45 ms |
| App RSS | 114 MiB | 164 MiB | 163 MiB |

Saved reads already skip the proxy. Reusing one read-only SQLite connection avoids opening a connection on every request. At sixteen concurrent reads, p95 fell from 6.34 ms to 5.45 ms. Eight-way p95 varied across runs. An earlier paired run moved from 4.84 ms to 3.74 ms at eight-way concurrency and from 6.07 ms to 5.51 ms at sixteen-way concurrency. The hybrid still uses more memory because both app processes remain resident. The benchmark found a 1–2 MiB hybrid RSS change on this workload.

Public AI, SerpAPI, and scientific and docking job polling now run directly in FastAPI. The scientific worker reads just the state needed for cancellation checks. Validated upload bundles and results still cross the private boundary for the retained scientific adapters, and each runtime has its own connection pools for the services it uses. The benchmarks support the SQLite read change. Measuring any gain from changing the remaining private transfers or connection pools would require a separate workload.

## Production readiness and remaining JavaScript

One FastAPI instance and one private Express instance passed the local hybrid checks. Multi-instance deployments need shared request controls and shared private file storage. The JavaScript compatibility service is still required for the following operations.

- Paper discovery and biomedical provider aggregation, source verification, public PDFs and research watches.
- Document, figure, and analysis intake and execution adapters, scientific review mutations and private files.
- Prepared docking input validation, the Vina driver and authorized docking downloads.
- Zotero and Mendeley OAuth and sync, MCP, and explicit image generation.
- DOCX and PPTX generation, including layout and linked content.

React, Vite and browser-side export code continue using JavaScript independently of the backend. This hybrid configuration is the supported development baseline for Phase 4. Hosted performance and scaling remain unverified.

## Rollback

For a targeted rollback, pass `SCRAPETX_PYTHON_AI=0`, `SCRAPETX_PYTHON_CONNECTIONS=0` or `SCRAPETX_PYTHON_DOCKING=0` as needed. To move all scientific job ownership back to Express, set both `SCRAPETX_PYTHON_SCIENCE=0` and `SCRAPETX_PYTHON_MOLECULES=0`. Restart both app services together when changing queue ownership. With Compose, pass the switches in its shell environment or in the file supplied with `--env-file`.

For a full runtime rollback, stop the hybrid app and run `npm run dev:legacy` or `npm run start:legacy`. Clear any externally supplied private-bridge and Python queue variables. Keep the same browser origin, storage settings, scientific processor and data directory. Queued scientific jobs retain their records. A stopped worker may need its lease to expire. An interrupted Vina calculation requires a new run.

For a container rollback, stop the Compose stack while retaining its volumes. Build the root Dockerfile and mount the same volume at `/app/.data`. Preserve the application origin and private processor connection. The data formats require no downgrade. `3b6d483` is the starting hybrid reference and `87690b7318b8ef2b7521801ce3a05a3bf3c2900a` is the pre-Python primary entry point.
