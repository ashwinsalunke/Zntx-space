# Python-first architecture · Phase 4 development baseline

This stabilization audit starts from `333de39` on `codex/python-backend-migration`. FastAPI is the public application and owns the scientific job lifecycle. Express is a private supporting service for established integrations, formatting, and compatibility. The private Python scientific processor isolates document and chemistry workloads. Keep the existing React application and persisted interfaces.

## Service ownership

| Owner | Responsibilities |
| --- | --- |
| **FastAPI application** (`backend/app`) | Serves the React production build, public health and configuration, scoped records, library, history, drafts, and project attachment. Owns ScrapeTx AI task schemas, prompt compilation, citation identifiers and exact passage matching. Runs the Europe PMC transport, scientific query planning and ranking, SerpAPI status and searches, and the Python side of the encrypted vault. |
| **FastAPI application** (`backend/app/jobs.py`, `science_api.py`, `docking.py`) | Owns scientific admission, the queue, job IDs, progress, retries, cancellation, and revision-checked recovery. Assembles scientific reports and executes molecule jobs. Owns docking job state, scheduling, cancellation, and result manifests. |
| **Private scientific processor** (`scientific-service/scrapetx_science`) | Runs JATS, PDF, and dataset work and RDKit in bounded subprocesses. Renders figure regions and can use the optional approved DECIMER model. Runs molecular parsing, drawing and comparison, and retains source locations and figures. |
| **Express** (`server`) | Keeps the route families below, including their established validation, output formats, and rollback behavior. Scientific and docking compatibility adapters execute claims granted by FastAPI. |
| **React and Vite** (`src`, `shared`) | Owns rendering, Ketcher editing, dashboard and graph interactions, and browser-side export formatting. Browser requests keep the same public origin and API paths. The development launcher and build/test tooling remain JavaScript. |

## Remaining Express dependencies

| Route or integration | Retained implementation |
| --- | --- |
| `/api/papers`, `/api/discovery/*`, `/api/sources/*`, `/api/biomedical/*` | Search aggregation, history recording during search, provider lookups, PubMed fallback, Crossref, OpenAlex, arXiv and other catalogs, public regulatory sources, and compound identity lookup through PubChem and ChEMBL. Discovery calls the private Python Europe PMC transport. |
| `/api/source-pdf`, `/api/verification/*`, research watch source adapters | Public PDF eligibility and streaming, bibliography and drug identity checks, and source queries used by research watches. |
| `/api/scientific/documents`, `/api/scientific/jobs/{id}/intelligence`, `/figures`, `/figure-preview`, `/structure-comparison` under scoped jobs | Authorized document upload and normalization, report-child intake, existing research-intelligence engine, scientific figure orchestration and previews. Calls the Python ranking service and processor where applicable. |
| `/api/scientific/jobs/{id}/screening/{studyId}`, `/claims/{claimId}`, `/structures`, `/digitizations`, `/measurements/{measurementId}`, `/files/{fileId}` | The existing review actions, source attachments, digitization persistence, and private scientific file delivery. The report retains the difference between digitized estimates, reviewed structures, and measured data. |
| `GET /api/docking/status`, `/example`, `POST /api/docking/jobs`, `/jobs/{id}/files/{filename}`, private Vina driver | Runtime availability and example, prepared input and resource limits, one-time staging, pinned engine invocation, and authorized file downloads. |
| `/api/integrations/*`, `/api/library-sync/*`, `/api/images/*` | Owner-scoped MCP, Zotero and Mendeley auth and sync, OAuth callbacks, Cloudflare image generation, and image storage. These use the existing encrypted connector vault. |
| `/api/export/document`, `/api/export/slides` | DOCX and PPTX generation with the existing layout, images, sources and citations. |
| Rollback routes and shared contracts | Express retains standalone health, static delivery, records, library, history, drafts, and project attachment. The Python AI, SerpAPI, scientific-job and docking switches retain corresponding Express fallback routes. Export and search responses keep their current formats. |

## Ownership across restarts and storage

- Production runs one FastAPI application, one private Express service, and one scientific processor. The Python launchers explicitly use one worker so an inherited worker-count setting cannot start extra schedulers. Compose publishes only the gateway. Build-time packaging tools are removed from the Python and Node runtime images.
- FastAPI waits for the authenticated scientific adapter to be ready before claiming its queued work. Native molecule and report work can continue when that adapter is down. On claim, the stored revision, workspace, attempt and lease control execution. Express consumes the dispatch with an atomic revision update. Docking consumes an atomic staged-input marker before starting Vina. The existing caps, cancellation and recovery rules still apply.
- SQLite workspace reads use one retained read connection per Python app and bounded writes. The compatibility service opens persistent handles lazily for retained storage. Scientific and docking operations close their short-lived Python SQLite handles after use. Python and Express retain separate connections to their shared volume for job transitions, adapter work, record access and rollback.
- Supabase access is over PostgREST. Browser workspaces use the publishable key with scoped RLS. Scientific jobs and pgvector RPC calls use the server-only key. Python uses a shared bounded outbound HTTP pool and a separate pool for the local compatibility service. Connection pooling to PostgreSQL belongs to PostgREST. [Supabase API security](https://supabase.com/docs/guides/api/securing-your-api) · [PostgREST transactions](https://docs.postgrest.org/en/stable/references/transactions.html)
- Existing workspace, scientific, docking, and connector-vault rows stay in place. The same IDs, hashes, timestamps, encryption envelope, and sources remain readable across the runtimes. Existing Supabase migrations remain in order. The local tests use a separate Docker volume and a disposable Supabase database. [Storage and operating instructions](python-backend.md#database-and-storage)

## Service access, limits, and cancellation

- The gateway checks origin and rate limits and strips caller-supplied proxy and internal credentials. Backend-to-backend calls use a private credential with fixed addresses. The processor has its own bearer token. Express checks authorization before reading private bodies and restricts claim requests to 16 KiB. Private file and result routes validate the workspace and applicable project.
- Scientific intake retains the eight-file and 8 MiB decoded bundle limits, a 12 MiB transport limit, two active scientific jobs, a global queue of up to 12 active and queued jobs, up to four in one workspace, and at most three attempts per job. The processor bounds PDF pages, figure sizes, results, CPU, and subprocess time. The optional recognizer runs with a single slot.
- Docking retains one active job, up to two queued jobs, one active or queued job per workspace, its daily quota, and the existing parameter and time limits. Cancel signals reach the active private driver. Scientific cancellations close the processing stream and suppress late writes. An expired scientific lease can be retried from its saved inputs. Interrupted docking attempts require a new run.
- Provider credentials stay server-side, with no credential variables exposed to Vite. The shared SQLite vault uses a workspace- and provider-bound AES-GCM envelope. Both runtimes publish a complete new key atomically and preserve existing keys. The `.env.local` file, keys and data are excluded from Git and container build inputs. The credential-pattern scan found a synthetic test fixture.

## Phase 4 development rule

Implement new scientific algorithms in Python. Keep statistical and pharmaceutical analysis code alongside the scientific processor when it needs isolation, and use FastAPI for request contracts, authorization, job state, and results. Retain Express for its current responsibilities. New algorithms should carry units, methods, uncertainty and source locators through the existing evidence contracts, with deterministic scientific fixtures. Phase 4 algorithms are outside this stabilization change.

## Verification

| Check | Result |
| --- | --- |
| Node and Python suites | 286 Node tests and 45 Python unit tests passed. The isolated Supabase test for scoped pgvector caching and retrieval passed separately. The production Vite build and both production entry points passed their smoke checks. |
| Migrated API routes | The compatibility harness covered workspace aliases, attachment, health and storage contracts, all 11 public AI tasks, consent, citation correction, exact evidence and cancellation. Python fixtures exercised SerpAPI status and Google Search, Scholar, and Patents. The private paths rejected unauthorized calls and oversized claim bodies. |
| Phase 1 | SQLite and isolated Supabase checks processed JATS and supplementary data, validated RDKit, preserved project scope, reopened and exported reports, and checked cancellation and expired-lease recovery. The extraction benchmark matched 16 of 16 numerical values and source locations and handled all four expected missing values. |
| Phase 2 | Report-linked research intelligence, screening decisions, provenance, and pgvector scope passed. The hand-labeled corpus returned all three relevant top results, matched six study designs, and matched 13 exact supporting passages. |
| Phase 3 | Figure review, source-linked structure attachments and separate digitized estimates passed. The local DECIMER CPU model matched exact InChIKeys for two synthetic structures and four published structures. The graph digitization fixture recorded 0.001674 °C mean absolute vertical error on the 11-point NASA series. |
| Engine and browser | The prepared AutoDock Vina 1.2.7 fixture completed through the Python queue on macOS. In the Docker browser, the chart’s 61% reading opened the exact CSV row. A Ketcher round trip reached RDKit with the expected InChIKey and retained its review requirement. The reopened report fit the browser’s 347-pixel viewport. |
| Docker and recovery | The three services started healthy on ARM64. With Express stopped, native RDKit finished while a delegated document remained queued at attempt zero. Starting Express completed it on attempt one. The generated report reopened under 16 concurrent reads and denied a foreign workspace. |
| Connections and rollback | In an instrumented test, 32 concurrent workspace reads reused one SQLite read connection. Both the five-switch Compose rollback and the standalone Express image reopened the same persisted report. |

The scientific benchmarks used repository fixtures and made zero external AI calls. The package and production checks use the isolated services described in the [verification guide](python-backend.md#verification).

## Dependency audit

These scans were run on December 4, 2026.

The full npm audit moved from 13 affected package entries to zero after targeted updates. The production npm audit also returned zero. The existing Ketcher version and Node 22 requirement were retained by updating its vulnerable transitive dependencies within their major versions. After refreshing pip, `pip-audit` reported zero advisories in both core Python environments and the optional local DECIMER environment. [body-parser advisory](https://github.com/advisories/GHSA-27r3-jxmh-p828) · [cross-spawn advisory](https://github.com/advisories/GHSA-ghv9-86vm-4v8m) · [Immutable.js advisory](https://github.com/advisories/GHSA-v56q-mh7h-f735)

A clean image initially returned HTTP 500 with FastAPI 0.165 and transitive OpenTelemetry 1.46. Both Python requirements now pin OpenTelemetry API 1.45.3, and the rebuilt images passed the startup tests. Runtime images omit the unused pip and npm executables and their packages. The Debian builds apply the available `zlib1g` and PAM updates.

Docker Scout found zero critical findings in the rebuilt runtime images. The Bookworm base still accounts for 10 high findings in each Python image and 4 in Express, with overlap between images. The scan reported no fixed Bookworm package for those remaining findings. Review those base-image advisories against the deployment before release.

## Rollback and deployment checks

Use the verified individual switches or the standalone Express procedure with the same database and volume. Restart both application services together when changing queue ownership. Preserve the workspace capability, origin, credentials and private science service settings. [Rollback procedure](python-backend.md#rollback)

The local hybrid is the accepted development baseline. A hosted release still needs real Gemini and connector account checks, provider quota and timeout observation, reverse-proxy TLS and origin verification, persistent-volume ownership and backup restore, Linux Vina provisioning, and an optional DECIMER image/model decision. The target host and concurrency profile require their own verification.
