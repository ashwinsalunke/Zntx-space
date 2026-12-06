# ScrapeTx Phase 7.5 product validation

Audit window December 5–6, 2026. Branch `codex/product-validation-beta` starts at `93963dd`. Local SQLite and a fresh, disposable Supabase stack hosted the test records. Provider requests used public inputs, a licensed figure and synthetic calibration data. See the [beta advisory inventory](beta-advisories.csv) for the container scan.

## Readiness decision

ScrapeTx is a candidate for a **controlled, local beta with nonconfidential research data**. The shared or public release remains gated by the container advisories, deployment review and remaining provider checks. See the acceptance criteria below. The tested architecture is React and FastAPI with a private Express compatibility service and a separate Python scientific processor.

## Feature inventory

| Area | Status | Evidence and boundary |
| --- | --- | --- |
| Literature discovery, filters, comparison, source checks, PDF reader, citation generator | Partially verified | Live Crossref, Europe PMC metadata and NCBI results, exact DOI identity check, existing paging, retraction, ranking and PDF safeguards. Publisher access and per-provider result coverage vary. |
| Projects, saved searches, library, notebooks, templates, draft, literature workflow, slides and diagrams | Partially verified | Browser route checks plus persisted project association, notebook restore, recent-history deletion, document and presentation archive tests. Draft authoring and templates still need hands-on teaching-group evaluation. |
| Phase 1 source processing and Scientific Report | Verified on fixtures | JATS, PDF, CSV, table measurements, source locations, report linkage, RDKit and public/synthetic live multimodal extraction. Mixed or sparse real papers still need manual review. |
| Phase 2 research intelligence and source critique | Verified on fixtures | Ordered search, local and scoped semantic lookup, screening with reasons, study matrix, reference linkage, comparability and contradiction checks. Gaps and hypotheses are proposals for review. Coverage depends on the retrieved publications and represented data. |
| Phase 3 figure intelligence and recognition | Experimental | Source crop and attached reviewed structures, pinned CPU DECIMER benchmark and Ketcher route implemented. Optional model installation and broad independent evaluation are pending. |
| Graph digitization | Experimental | Manually placed calibration anchors and points retained with source locations. Estimates have a separate data kind. No statistical use as original observations. |
| Molecular docking | Partially verified | Real Vina tutorial through the Python queue on macOS and real pinned native Linux ARM64 executable in Docker. User-prepared inputs, binding hypotheses and score interpretation require scientific review. |
| Phase 4 datasets and statistics | Verified on fixtures | Validated inputs, provenance-linked charts, original rows, deterministic numerical results and reproducibility archives. Inference checks cover the implemented methods and their stated assumptions. |
| Pharmaceutical calculations and reviewed pooling | Partially verified | Synthetic references for dissolution, calibration, stability, NCA and reviewed meta-analysis. No broad external validation by formulation, analyte, assay or study design. |
| Phase 5 knowledge graph | Verified on fixtures | Source-bound relations, conflicting evidence, scoped search, snapshots, reviewed revisions and CSV/JSON. Model-inferred paths remain hypotheses. External identity and vocabulary coverage is limited to the configured integrations. |
| Phase 6 laboratory, samples and formulations | Verified on fixtures | Browser initialization and API journey from experiment design and independent protocol review to observation, exact mass, statistical evidence and report. Browser capabilities and reviewer keys identify access, with no regulated identity or signature workflow. |
| Phase 7 advanced research sessions | Partially verified | Approved plan, evidence retrieval, tool limits, checkpoints, pause/resume, cancellation, restart, deterministic verification, project or lab scope, and report export. Live optional Gemini paths were smoke-tested. Wider scientific reasoning and long-run provider reliability remain open. |
| Agents, research watches and integrations | Partially verified | Curated agent templates and on-demand watches, supported source queries, and connector contract tests. No unattended research schedule for the advertised watch cadence. Live account linking and image generation were outside the disposable beta run. |
| Training data and evaluation | Experimental | Offline manifest checks approved public example rights, split separation and attribution. No automated training, private-history collection, trained science model, or broad held-out expert corpus. |

## End-to-end workflows

| Journey | Result |
| --- | --- |
| A. Literature | Live discovery and exact DOI check for a public methylxanthine review. After the automatic Europe PMC download timed out, the authorized XML upload passed processing, screening, evidence retrieval and the cited Markdown export. The parser retained the CC BY 4.0 license, 12 sections, six tables and six figures. |
| B. Chemical intelligence | Live PubChem identity lookup, RDKit calculation and a linked report in Chrome. The official figure fixture passed recognition with the optional local DECIMER worker. The API checked structure review, attachment and unauthorized download rejection. The complete Ketcher editing session still needs a manual pass. |
| C. Experimental data | Chrome uploaded a CSV after consent, ran descriptive statistics, resolved the exact contributing row, downloaded the ZIP and reopened the report. SQLite and Supabase runs checked versioned datasets, deterministic analysis and source locators. |
| D. Pharmaceutical R&D | Chrome created a laboratory identity and opened the project. HTTP integration used independent review, pinned protocol revisions, formulation and sample records, evidence-linked observation/statistics and lab DOCX/ZIP export. |
| E. Advanced session | In Chrome, the local run required plan approval, opened linked evidence on mobile, backed out using Escape, exported JSON/Markdown/DOCX and reopened. The isolated integration tested pause, resume, stale revision rejection, deletion, interrupted leases and restart recovery. |

The regression harness exercised missing and invalid inputs, unauthorized scopes, malformed provider data, duplicate submissions, interruption, provider failure, file checks and cancellation. The uploaded adversarial fixture was a synthetic JATS document. Its embedded instruction could not select tools, authorize an external call or change an unsupported claim into verified evidence.

## Scientific validation

| Check | Measured result | Coverage |
| --- | --- | --- |
| Structured extraction | 16/16 annotated numerical values and source locations. 4/4 expected omissions remained unfilled. | Synthetic JATS and supplement fixtures. |
| Identity and descriptors | Exact reviewed InChIKeys in recognition and molecule jobs, reference property checks and accepted input boundaries. | Public PubChem identities and synthetic molecules. Descriptor performance on salts, mixtures and unusual stereochemistry needs wider validation. |
| DECIMER | 2/2 synthetic InChIKeys and 4/4 published-panel InChIKeys. One synthetic stereocenter matched. | The published panel contains no assigned stereocenters. Model cold-load runs were approximately 39–42 seconds and 2.02 GiB at peak for these samples. |
| Graph digitization | Four synthetic positions below 5 × 10⁻¹² absolute error. Eleven NASA markers measured 0.00167 °C mean and 0.00585 °C maximum absolute vertical error. | Manually identified points in a published chart compared with the underlying table. |
| Statistics and pharmaceutical computation | 32 numerical checks. Largest absolute error against fixture values was 8.88×10⁻¹⁵. Independent reference regression and ANOVA passed. | The synthetic checks cover descriptive statistics, hypothesis tests, ANOVA, regression, dissolution, calibration, stability, NCA and reviewed meta-analysis. NIST Norris slope and intercept and SiRstv F, effect-size ratio and degrees of freedom were checked separately. |
| Units, uncertainty, missing values and formulation mass | Original units, conditions, uncertainty, row identities and missing values retained in targeted checks. Independent approval and exact mass rules passed representative lab fixtures. | Incompatible units, incomplete records and unsupported fits require an explicit correction or review. No general equivalence or pooled comparison is implied. |

The two NIST references add observed data in calibration and resistivity. The recognition and graph tests use a small amount of external material. These tests qualify the specific calculations or examples described in the table. They leave other datasets and scientific interpretations to the researcher. [Statistical data provenance](../fixtures/scientific/statistics/README.md) · [Figure and graph provenance](../fixtures/scientific/vision/README.md) · [NASA GISTEMP chart](https://data.giss.nasa.gov/gistemp/graphs_v4/graph_data/Global_Mean_Estimates_based_on_Land_and_Ocean_Data/graph.png)

## Live providers

| Integration | Observation |
| --- | --- |
| PubMed | NCBI returned 20 indexed results with source identifiers and retrieval method. Fixture tests exercised the labeled Europe PMC fallback and advanced-query limits. |
| Europe PMC | Metadata worked, including recovered retries. Direct authorized XML responses took 12.94 s and 15.69 s. Two attempts through the container remained bounded and timed out for the selected document even after the budget fix. |
| Crossref | Aggregation returned records and the published review matched an exact DOI. Source update fixtures covered correction and retraction direction. Crossmark displays an external DOI-specific link. |
| PubChem and ChEMBL | PubChem resolved aspirin to a structure record. ChEMBL enrichment was optional and returned HTTP 500 in the aspirin test. The result retained PubChem provenance and showed the warning. |
| ClinicalTrials.gov and openFDA | Registry metadata and FAERS aggregate retrieval succeeded. Adverse-event counts retain their reporting limitations. |
| arXiv, Grants.gov, DataCite and PyPI | Each returned genuine records through the source route. The UI identifies preprints and catalog metadata. |
| Gemini | Live ordinary text synthesis, schema-constrained reranking, embeddings and image/text extraction. The ordinary text call produced a cited synthetic summary in about 1.36 s. See measured usage below. |
| SerpAPI, Zotero and Mendeley | Account connectors are implemented and covered by mock-based contract tests. No live account credential was loaded into the isolated browser workspaces. Google Search, Scholar and Patents have SerpAPI-backed searches when configured. Provider sites and offered external links remain usable independently. |
| Cloudflare, MCP and commercial research services | Cloudflare image generation and configurable MCP exist. Their live credentials and operations were outside the beta run. Commercial databases are not included as an audited provider entitlement. |

## AI quality and cost

The offline Phase 7 corpus passed 17 synthetic and five public-reference cases. In the live public comparison the local, semantic and reranked aspirin sessions each selected 12 index records. Each produced nine statements with matching evidence IDs and quote digests. Relevance in the captured example was five aspirin-title matches among the first five results per mode. This is a coarse relevance check. A digest match verifies fidelity to the retrieved excerpt. It cannot establish population fit, causality, or the validity of a scientific inference.

The regression tests cover wrong IDs, unsupported claims, exact vs approximate numbers, incompatible units, conflicting graph evidence, abstention and provider outage. The source-passage test for live multimodal extraction returned one candidate numeric value and four image labels. The app retained the excerpt, the figure reference and provisional review status. The tested model routes choose supplied evidence or suggest extraction candidates. They do not independently certify methods or findings.

| Live scenario | Wall time | Public attempts / retries | Model calls | Input and output tokens | Estimated USD |
| --- | --- | --- | --- | --- | --- |
| Local literature | 8.18 s | 2 / 1 | 0 | No model tokens | 0 |
| Public reranking | 2.74 s | 1 / 0 | 1 structured generation | 1,162 in, 245 out | 0.0009611 |
| Public semantic ranking | 8.20 s | 2 / 1 | 1 embedding batch | 656 estimated in, actual count unavailable | 0.0000984 |
| Multimodal extraction | 5.64 s | 0 / 0 | 1 structured generation | 1,265 in, 187 out | 0.0008470 |

These are successful runs before the source-cache change. Response counts are provider receipts. Model prices used were USD 0.30 per million input and 2.50 per million output for the tested Flash-Lite model and 0.15 per million input for the tested embedding model. Dollar values are standard-rate estimates. The provider returned no actual bill or token count for the embedding. Canceled or failed calls can incur cost without complete receipts. Three individual live runs and a separate multimodal upload cannot forecast future user bills or rank the modes globally. [Google Gemini API pricing](https://aistudio.google.com/docs/pricing)

The newest gateway caches successful small metadata pages for 120 seconds within the same workspace, project and lab scope. It requests up to 12 records for the bounded research session. It keeps the original retrieval timestamp, reports each cache hit and counts zero provider attempts for a hit. The existing ranking cache continues to report embedding hits separately. The regression tests verified scope, expiry, failure behavior and retrieval timestamps with controlled responses. The final attempt to confirm a live cache hit reached Europe PMC timeouts, which remained uncached.

## Frontend and accessibility

The Chromium regression scanned 33 URLs and entry states at 320, 375, 768, 1024, 1440 and 1920 CSS px. The axe checks ran at 320 and 1920 px in reduced-motion mode. The populated workflow exercised project selection, optional examples, labeled file and consent controls, arrow-key report tabs, opening and closing a mobile evidence dialog, visible errors and saved result reopening. The design, typography and sidebar animation remained intact.

Found and fixed low-contrast secondary copy, a missing-notebook error, a notebook link distinction, and overflow in the Library toolbar and agent routines at narrower widths. The project form now offers optional editable examples for a literature review, calibration data and formulation research. The examples change the question field and retain focus so the researcher can edit the example. They create no evidence or project by themselves.

Keyboard and visual coverage reflects the exercised states. Safari, assistive-technology announcements, drag-only chart interactions, every populated filter combination and all custom modal content still need human beta review.

## Backend performance

| Workload | Concurrency | p50 | p95 | p99 | Throughput |
| --- | ---: | ---: | ---: | ---: | ---: |
| SQLite project reads, Docker loopback | 1 | 2.26 ms | 4.37 ms | 33.92 ms | 353/s |
| SQLite project reads, Docker loopback | 4 | 2.35 ms | 3.68 ms | 4.18 ms | 1,631/s |
| SQLite project reads, Docker loopback | 12 | 3.29 ms | 5.20 ms | 5.63 ms | 3,367/s |

The reads used 96 requests per level against an empty disposable project list. The last eight-session benchmark at concurrency four measured p50/p95 of 76.55/87.66 ms in SQLite and 168.15/252.73 ms in local PostgREST. For 32 saved results at concurrency eight, p50/p95 were 7.12/9.28 ms and 16.99/22.43 ms respectively. Provider latency was excluded from those fixtures. One after-run Docker sample was about 46 MiB FastAPI, 82 MiB Express and 35 MiB scientific service. CPU readings ranged from idle to about 3% at the sampling point. These figures describe a single Mac and Linux VM.

A warmed 5,000-row ordinary least-squares run had p95 9.54 ms. A fresh local Python process took a median 687.67 ms and p95 760.7 ms with imports and process startup. The timeout/cancellation boundary intentionally uses isolated child processes for scientific work. A worker pool would need demonstrated throughput gains and tests for per-job termination, memory cleanup and resource ownership. The audit retained the current isolation model.

FastAPI reuses one private HTTP client and one services client within its lifespan. The compatibility service uses the same persistent data volume and still renders Office documents, prepares uploads and runs Vina. SQLite queues use revisioned leases. Concurrent submissions, stale saves and post-cancellation commits were exercised without duplicate surviving work. The other service ownership and rollback paths are in the [backend operating guide](python-backend.md).

The fallback implementation shares some routing, vocabulary and worker contracts with the Python owners. Parity tests remain the safeguard for these deliberate duplicates. The release build still warns about large optional frontend chunks. Check first-open times for the editor, PDF and molecular tools with the beta group before splitting dependencies.

## Database, authorization and backups

The fresh local PostgreSQL 17 stack applied all eight migrations in order. All 15 application tables had RLS enabled. The public schema had 39 indexes and 14 foreign keys. The pgvector integration checked scoped write, read and cosine rank. The stored-job endpoints and vector RPC rejected browser-role access, while workspace routes required the appropriate browser capability. The laboratory checked actor role, independent review, revision conflicts and revocation. Verify deployment-specific policy and scale on the target stack before approving production.

SQLite backups of the workspace and three populated scientific databases passed integrity checks and matched SQL dumps of their source data. PostgreSQL dump and restore were performed into a separate database with appropriate local roles. Row hashes and RLS policy definitions matched across the 15 public application tables. A restore attempted under a less privileged role could not assign managed schema owners, so the successful restore used the disposable stack's local Supabase admin role. Use the provider-supported backup procedure for hosted infrastructure.

Keep primary data, original assets and local connector-vault database/key paired. Ownership and access checks apply to saved originals and download endpoints. Private exports need the same authorization as the records they contain. Workspace capabilities provide scoped access and do not include account recovery or enterprise identity. A copied file remains outside subsequent workspace deletion and revocation.

## Security audit

| Area | Finding and verification |
| --- | --- |
| Credentials, service boundary and logs | Tracked-file scan considered common credential patterns. Runtime secrets stayed in ignored environment files or the private vault. Server features used separate service credentials and rejected unauthenticated worker access. Access logs record route families, request IDs and status without payloads. Scan coverage excludes user devices, remote history, and external billing logs. |
| Authorization and injection safeguards | Scoped records and exports, parameterized SQLite statements, bounded PostgREST filters, Office escaping, external link validation and CSV text neutralization. The CSV change retained comma/quote escaping and signed scientific values. The authoritative JSON/ZIP originals retain their underlying data. Spreadsheet behavior can differ after a file is edited and saved in a spreadsheet program. [OWASP CSV guidance](https://community.owasp.org/attacks/CSV_Injection) |
| Files and provider requests | Checked upload types and limits, worker authorization, public PDF DNS/redirect validation and fixed upstream routes, prompt-injection constraints, bounded retries and failure reporting. No private user documents were sent to an external API during the audit. |
| Rate limits | A loopback burst reached the normal 429 response. Current limits and caches are process-local. Multi-instance or paid public access requires review of the trusted proxy, shared rate controls and quotas. |
| Dependencies | npm, production npm and pip advisory scans returned zero known advisories for the tested package sets. Container scans covered the additional OS and bundled native dependencies. Migrated `libzstd1` to the available Bookworm fix and moved the transitive Canvas package to 1.2.1 with patched Tokio. Both reported issues disappeared from the rescans. |

Docker Scout reported 73 advisories on each Python image and 52 on Express. It reported 10 high per Python image and four high on Express. Images share packages and advisories, so these are image counts. The following table interprets the high-severity package findings without reproducing attacks. The full CSV retains scanner results, including unmatched mappings.

| Advisory | Package and confirmed patch status | Relevant exposure and mitigation |
| --- | --- | --- |
| CVE-2026-107493, CVE-2026-107496, CVE-2026-84786 | OpenSSL 3.0.22 Bookworm open. Trixie 3.5.10-1~deb13u1 has fixes. | Affected uses involve PEM stack handling, CMS encryption or DANE. Standard HTTPS client use was exercised. The audit found no application entry point exposing those specialized interfaces. Verify reachability on the target image and use a supported patched base once qualified. [OpenSSL advisory](https://openssl-library.org/news/secadv/20261124.txt) |
| CVE-2026-119373, CVE-2026-119374, CVE-2026-119379 | SQLite 3.40.1 Bookworm open. Debian unstable lists 3.54.1-1 as fixed. | The cases require affected FTS5 or changeset features. The application uses its own schema and managed database files. Keep imported database files and changesets outside the upload surface. Check optional libraries separately before release. [Debian tracker](https://security-tracker.debian.org/tracker/CVE-2026-119373) |
| CVE-2026-53613, CVE-2026-53615 | util-linux 2.38.1 Bookworm open. Debian records Trixie 2.41.5-0+deb13u1 as fixed. | The reports concern mount restrictions and block-device parsing. Retain non-root containers and avoid privileged mounts and device exposure. [Debian tracker](https://security-tracker.debian.org/tracker/CVE-2026-53613) |
| CVE-2026-84243 | glibc 2.36 Bookworm open. Debian unstable lists 2.43-8 as fixed. | The report depends on attacker-influenced locale environment and a writable catalog. Runtime subprocess environments are controlled. Keep locale and catalog configuration outside request control. [Debian tracker](https://security-tracker.debian.org/tracker/CVE-2026-84243) |
| CVE-2026-76844 | Scout attributed it to zlib. The official tracker identifies a different package. | Retain the scanner row for reconciliation. Runtime package applicability is unconfirmed. [Debian tracker](https://security-tracker.debian.org/tracker/CVE-2026-76844) |

The available Zstandard fix was `1.5.4+dfsg2-5+deb12u1`. The Express image previously included the Canvas-native Tokio advisory `RUSTSEC-2026-0386`. Its current Canvas SBOM lists Tokio 1.54.1. Keep image scanning, reachability review and platform-specific rebuilds in the release checklist. [Debian Zstandard fix](https://security-tracker.debian.org/tracker/CVE-2026-124851) · [RustSec advisory](https://rustsec.org/advisories/RUSTSEC-2026-0386.html)

## Exports and reproducibility

The run checked Word and PowerPoint package internals, source metadata, Markdown and JSON links, CSV quoting, structure MOL/SDF records, SVG bytes and figure provenance. The native scientific integration recovered reviewed records and compared the same statistics ZIP byte-for-byte after restart. Unit tests checked source hashes, archived manifest checksums and original dataset bytes. Laboratory ZIP contains reviewed data and text with source locators. Session Markdown, DOCX and JSON omit passages without eligible redistribution license metadata.

Template `.tex`, research data, diagram and graph formats have existing tests for selected output paths. Optional visual variants and third-party editor compatibility need human review. The Scientific Report, Figure Evidence and dataset bundles are workspace downloads. Raw excerpts and user-entered identifiers may exist in those private bundles. Export only from scopes the user controls and review licensing before distributing these files. The audited authorization tests guard the actual scoped download requests.

## Deployment and rollback

Docker built and started the three runtime images. Stopping the scientific service changed readiness to false while the gateway stayed live. Restarting the worker restored readiness. Restarting the gateway preserved the saved fixture. A local TLS reverse proxy with a test certificate served a deep link and same-origin API traffic, rejected an unrelated origin and blocked the private route. Real production certificates, host firewall, rate policy, proxy timeout, storage ownership in the target environment, monitored uptime, AMD64 deployment and real backup retention remain production checks.

Linux ARM64 Vina 1.2.7 passed the pinned SHA-256 check, `--version` and the bundled tutorial in a non-root disposable container. The queue and scoped scores export were exercised through the existing Mac binary. On the target host, provision a verified executable for its architecture, make it available read-only to the private compatibility service, and set `DOCKING_VINA_PATH`. The standard image does not bundle Vina or the optional DECIMER model. [Docking setup](docking.md) · [Deployment setup](deployment.md)

To roll back only research sessions, set `SCRAPETX_RESEARCH_SESSIONS=0` and restart FastAPI. Preserve the scoped session records. The isolated rollback test reopened the previous Scientific Report and later recovered the saved session after enabling the feature. For an application rollback, pin the previously verified build or use the documented legacy switches with the existing volume. Keep matching gateway and worker versions, capture a consistent volume/database backup, and restart both application services when reassigning queue ownership. Use the verified restoration procedure if data restoration is required. [Backend rollback](python-backend.md#rollback)

## Fixed issues

| Priority | Fix |
| --- | --- |
| P1 | Scientific preprocessing rejects underflowing nonzero inputs and preserves literal zero. The statistical engine version advanced to 1.0.1 so results produced by the updated parser have distinct provenance and cache identity. |
| P1 | Europe PMC full-text downloads have a 42-second total ceiling and a 22-second per-attempt limit. Metadata keeps its shorter budget. The private bridge allows time for either response and still surfaces provider failures. |
| P2 | Successful public-session metadata is cached per authorized scope and reports retained timestamps, hits and actual requests separately. |
| P2 | New JATS extraction retains supported linked license declarations inside license paragraphs. Ambiguous declarations stay unresolved. Previously saved source metadata keeps its original value. |
| P2 | Spreadsheet exports share a defensive cell encoder. The Debian Zstandard and Canvas/Tokio patches are applied to the runtime dependency chain. |
| P2 | Responsive alignment, contrast, focus feedback, missing-record legibility and optional project examples were improved within the existing interface. |

## Beta user experience

| Audience | First task | Review during the trial |
| --- | --- | --- |
| B.Pharm students | Create a project from a sample question and collect a small reading list. | Can students tell an index hit from verified passage evidence? |
| M.Pharm researchers | Upload a calibration or release dataset and open the evidence behind a calculated value. | Can researchers find units, assumptions and the contributing rows? |
| PhD scholars | Screen records, attach evidence and export a reproducible session report. | Can reviewers reconstruct inclusion decisions and limitations? |
| Pharmacy faculty | Review a student's source check and protocol revision. | Can instructors understand independent review and distinguish modeled from observed data? |
| Pharmaceutical research staff | Use public or synthetic formulation and assay data to test record traceability. | Evaluate consent, role boundaries and export handling before any use with proprietary records. |

Controlled beta checklist

- Run with a disposable local workspace and synthetic or public data. Keep the test provider budget and supported tasks visible.
- Complete the appropriate researcher journey and reopen it after restart.
- Check at least one passage, one original observation, one stated limit and one export.
- Have an independent reviewer confirm scientific interpretation and record unexpected or missing results.
- Keep private workloads inside an approved environment and review license and disclosure before sharing any bundle.

Beta acceptance requires each core local journey on the test fixture, evidence and access checks, at least desktop and mobile walkthroughs, rollback and restored data, and documented limitations. The remaining live full-text instability is visible with an authorized upload path. For shared or production rollout, require target-host security triage, confirmed identity and key-recovery requirements, production-like load and restoration, live account and quota checks, representative independent evaluation, and operator approval. Beta evidence is for research use and does not establish clinical or regulatory suitability.

## Automated verification

- Passed 289 Node tests, 75 FastAPI unit tests and 29 private processor unit tests. The pgvector test skipped appropriately in the unit run and passed in the separate disposable integration.
- Production build and both entry-point smoke tests passed. SQLite and isolated Supabase full workflow checks passed, including scoped exports, job ownership, cancellation and recovery.
- Final Chrome route scan and populated desktop/mobile workflows passed. Container images built and their private-service health checks passed. The loopback TLS proxy checks passed.

## Open issues

| Priority | Open check |
| --- | --- |
| P1 | Repeat automated Europe PMC full-text retrieval and intermittent metadata searches from the target environment. The authorized XML upload workflow passed. |
| P1 | Resolve or formally assess the remaining container findings before external access. Verify proxy, secrets, account recovery, access logs and restore on the approved target. |
| P2 | Exercise live account connectors using dedicated test credentials and explicit consent. Test rate-limit behavior with the target provider plans. |
| P2 | Expand independent scientific validation and expert review of citation support, comparable studies, supported bounds and optional DECIMER. |
| P2 | Complete real-user accessibility, cross-browser, Ketcher and external Office application checks. Current browser coverage uses Chrome and selected populated paths. |

## Reproduce the checks

```sh
npm ci
npm test
npm run build
npm run verify:backend
npm run verify:production
BACKEND_TEST_PYTHON=1 npm run verify:production
backend/.venv/bin/python -m unittest discover -s backend/tests
(cd scientific-service && .venv/bin/python -m unittest discover -s tests)
BACKEND_TEST_PYTHON=1 SCIENTIFIC_VERIFY_RESEARCH=1 SCIENTIFIC_VERIFY_HOSTILE=1 npm run verify:scientific
BACKEND_TEST_PYTHON=1 SCIENTIFIC_VERIFY_RESEARCH=1 SCIENTIFIC_STAGING_DIR=/path/to/disposable-supabase npm run verify:scientific
node scripts/benchmark-figure-digitization.mjs
node scripts/benchmark-beta-local.mjs 5445
npm install --prefix .tools/beta --no-save playwright@1.65.2 axe-core@4.14.1
NODE_PATH=.tools/beta/node_modules node scripts/verify-beta-ui.cjs 5445
NODE_PATH=.tools/beta/node_modules node scripts/verify-beta-journeys.cjs 5445
```

Start a disposable local server with the three-service Compose setup before the browser checks. Change the port to match the local instance. Use a fresh process for the request benchmark to leave headroom under its normal rate limit. The scientific integration refuses a hosted staging URL. Set `DOCKING_VERIFY_BINARY` for the native tutorial and follow the [scientific vision guide](scientific-vision.md) for the optional DECIMER test.

Live calls require consent and existing server-only credentials. To repeat with the public/synthetic inputs, set `BACKEND_TEST_PYTHON=1 SCIENTIFIC_VERIFY_LIVE=1` and run `node --env-file=.env.local scripts/verify-scientific.mjs`. Use `SCIENTIFIC_VERIFY_LIVE=sessions` to repeat just the model modes. Supply the three `SCIENTIFIC_*_USD_PER_MTOK` prices from the current provider pricing if estimated costs are needed. The harness only passes a small allowlist of AI settings to the isolated gateway and does not load Supabase settings in this mode.

Raw diagnostic outputs are local under the ignored `.tools/beta/` directory. The commit containing this report is the audit snapshot. See the branch history for the individual fixes.
