# Pharmaceutical R&D workspace

Open **Research Projects → Open laboratory**. The existing project selector determines which laboratory is open. You can also enter from **Notebooks**. Set up the owner identity once per browser workspace, save its access key, and issue a separate reviewer key for independent review.

## Implemented workflows

| Area | Workflow |
| --- | --- |
| Experiments | Record objectives, hypotheses, variables, controls, groups, replicates, conditions, methods, schedules, equipment, interpretation and limitations. Request design review, start after approval, append observations with original units and source links, then complete and submit the results for review. Corrections retain the original reading, reason, author and date. |
| Protocols | Maintain reviewed versions with materials, equipment, structured steps and references. An experiment pins a specific reviewed revision and digest. Record deviations in the experiment. |
| Formulations | Record batch identifiers, ingredient roles and identity references. Python uses decimal arithmetic to convert µg, mg, g and kg and calculate weight fractions. The editor identifies incomplete quantities and differences from the declared batch mass. Compare exact versions side by side. |
| Planning and samples | Record objectives, evidence gaps, proposed work, milestones, sample and batch identifiers, supplier and retest notes, recorded storage conditions and links to experiment revisions. |
| Data and statistics | Process authorized files using existing scientific jobs. Link saved papers, notes, PDFs, images, extracted measurements, validated molecular structures, digitized series, datasets and statistical analyses. Open the exact dataset or estimate in Scientific Statistics. Formulation records link to dissolution, calibration and stability analysis. |
| Knowledge graph | Explore private project records, observations, conclusions and linked artifacts. Each edge points to its revision, digest, review status and source. Link existing Phase 5 graph versions, snapshots and entities. Export evidence in JSON or CSV. |
| Assistant | Review scope, source coverage and analysis assumptions locally. Compare linked readings with their original units and verification statuses. Optional AI interpretation uses a selected saved analysis after explicit consent. |
| Research reports | Preview a report from pinned record revisions, documented results, deterministic estimates and references. Download Markdown, DOCX or a reproducibility ZIP. |

## Record model and audit history

FastAPI owns the laboratory API. React uses the existing project and notebook system. The private Python scientific processor retains responsibility for document extraction, RDKit and statistics. Express renders DOCX through the authenticated compatibility interface.

- Each member has an ID, label, role, creation time and optional revocation time. Storage retains the SHA-256 hash of the independently generated 256-bit access key.
- Record heads track workspace, project, type, author, status and revision. Each write stores a canonical revision, previous digest, contributor, operation and timestamp alongside the head update in one transaction.
- Experiment design and results reviews are distinct. An approval is tied to the submitted revision. Material changes before starting require a fresh design review. Once started, method changes belong in the deviations field. An author, submitter or contributing editor cannot review that record.
- Corrections link to the original observation ID. The prior reading remains visible as amended. A completed experiment has at least one researcher-recorded observation.
- Source links carry IDs, dates, locations and digests where available. A note link records its digest at association and opens the current notebook. A lab link opens a specific immutable revision.
- SQLite adds `laboratory.sqlite` under the existing scientific data directory. Supabase migration `20261205093502_pharmaceutical_rnd_workspace.sql` adds member, record and revision tables with RLS, explicit grants and invoker RPCs. The gateway holds the service credential. [Supabase Data API controls](https://supabase.com/docs/guides/api/securing-your-api)

## API

Send `X-Workspace-Token` for all lab routes. An issued `X-Lab-Token` is also required for project access and member management. Project routes require `X-Research-Project` to match the route project ID and an authorized project in the current workspace. Writes take JSON. Issued access keys are returned once and omitted from member lists.

| Route | Contract |
| --- | --- |
| `GET /api/lab/identity` | Initialization status and optional open identity. |
| `POST /api/lab/identity/bootstrap` | Create the first owner using `label`. |
| `GET, POST /api/lab/identities` | Owner lists members or issues a key with `label` and `role`. |
| `DELETE /api/lab/identities/{member}` | Owner revokes a researcher or reviewer key. |
| `GET /api/lab/projects/{id}` | Read objective, record heads, scientific jobs, activity and editor metadata. |
| `GET …/sources/{kind}?parent={id}` | List project attachments. Child sources take their document, figure, report or graph parent. |
| `POST …/records` | Create a draft with a client-generated 32-character hexadecimal `id`, `kind`, `title` and optional `data`. |
| `GET, PATCH …/records/{record}` | Open the current revision or append an action with `expectedRevision`. Actions include `edit`, `submit_design`, `start`, `observe`, `correct`, `complete`, `submit`, `review`, `reopen` and `archive`. An identical replay returns the saved revision. A competing write returns `409`. |
| `GET …/records/{record}/revisions[/{revision}]` | Open the revision history or a specific immutable revision. |
| `POST …/compare` | Compare 2–6 scoped `{id, revision}` pairs via `formulations`. |
| `GET …/graph` | Explore by query, node, relationship, evidence status, depth and page. Pass `edge` and `version` to inspect evidence. Pass `format=json` or `csv` to export. |
| `POST …/records/{record}/assistant` | Supply `revision` for local review. Add a linked `analysisKey` and `shareWithAi: true` for optional interpretation. |
| `GET …/records/{record}/exports/{md,docx,zip}?revision={n}` | Build the selected record revision and its pinned evidence. |

`data` accepts schema-checked `fields`, scoped `links` and `related` revisions, and record-specific `protocol`, `steps` or `composition` fields. Responses include `record`, `version.entry`, `version.digest` and `version.previous_digest`. [Phase 6 design](pharmaceutical-rnd-workspace-design.md)

## Permissions, privacy and limits

An owner manages keys and records. A researcher writes their own records. A reviewer reads records and decides independently submitted revisions. Roles apply within their assigned workspace. Cross-project links are checked on the gateway. Keys are stored in the browser tab’s session storage. Reopening requires a saved key if that session is lost.

Original uploads keep their existing scientific job and workspace authorization. Laboratory notes, roles, graphs and revision history also require the lab key. Private graph projections stay within the laboratory API. The Phase 5 memory keeps its independent review and opt-in rules. Gemini receives the selected analysis method and aggregate metrics after explicit consent. Raw documents, protocol steps, formulation details and notebook text stay on the local analysis path.

Mass calculations use compatible mass units and require a matching declared batch total before submission. Incomplete compositions display their known mass. Percentages are rounded to six decimal places. These calculations and independent reviews support research records. Chemical safety, product stability, treatment suitability, formal electronic signatures and regulated validation require separate assessment.

Limits are 96 KB per revision, 80 revisions per record, 64 records per project and 160 records per workspace. History is capped at 8 MB per project and 24 MB per workspace. Graph traversal and the number of projected observations are bounded. ZIP content is capped at 6 MiB before compression. Bundles include eligible CSV/TSV originals, analysis specifications, locators, digitized estimates and checksums. Article PDFs, figures and licensed passages remain linked at source.

## Startup and rollback

Phase 6 adds no production environment variables or dependencies. Install the two Python environments, then run the existing launcher with the local scientific service. [Python backend setup](python-backend.md)

```sh
npm ci
test -e .env.local || cp .env.example .env.local
SCRAPETX_RUN_SCIENCE=1 npm run dev
```

Open port 5173. For a built stack, provision the existing private service credentials, then start Compose.

```sh
SCRAPETX_RUNTIME_ENV=.env.local docker compose --env-file .env.local up --build --wait
```

For local data, leave Supabase settings empty and use `SCIENTIFIC_STORAGE=sqlite`. The PostgreSQL migration was exercised on a disposable loopback stack. Before a separately approved hosted release, stage the additive migration against the current hosted schema and test backup, migration, restore and private service access. Keep the data directory or volume persistent for originals.

For rollback, stop Phase 6, back up its volume, and start the Phase 5 build from `43c515c` against the same existing data. Keep the extra laboratory tables or SQLite file for reopening Phase 6. The existing Express rollback switches remain available for the previous API contracts. [Architecture and rollback](python-architecture-stabilization.md#rollback-and-deployment-checks)

## Verification commands

The lab integration runs the report, statistics and graph checks and reaches the real processors and export service. The isolated Supabase runner requires a loopback API.

```sh
npm test
backend/.venv/bin/python -m unittest discover -s backend/tests -v
(cd scientific-service && .venv/bin/python -m unittest discover -s tests -v)
npm run build
BACKEND_TEST_PYTHON=1 npm run verify:backend
BACKEND_TEST_PYTHON=1 npm run verify:production
BACKEND_TEST_PYTHON=1 SCIENTIFIC_VERIFY_LAB=1 SCIENTIFIC_BENCH_LAB=1 npm run verify:scientific
BACKEND_TEST_PYTHON=1 SCIENTIFIC_VERIFY_LAB=1 SCIENTIFIC_BENCH_LAB=1 \
  SCIENTIFIC_STAGING_DIR=/path/to/disposable-stack npm run verify:scientific
```

Release checks include a fresh container-security assessment, live Gemini and optional external provider tests, hosted migration approval and a production-target smoke test. The existing Docker base-image advisories remain tracked in the stability report. [Dependency audit](python-architecture-stabilization.md#dependency-audit)

## Phase 6 validation results

| Check | Observed result |
| --- | --- |
| Node tests | 286 passed. |
| Python tests | 56 gateway tests and 25 scientific processor tests passed. The separately enabled Supabase test passed on the isolated stack. |
| Build and Docker | Vite production build passed. FastAPI, private Express and the scientific processor were healthy in the local ARM64 Compose stack. Backend parity and production smoke checks passed. |
| Scientific fixtures | A 2,000 mg plus 18 g formulation retained its original units and yielded a 20 g batch with 10% and 90% fractions. A mixed volume/mass request returned 422. The calibration fixture yielded 2.5 mg/L and linked to the saved data row. The digitization fixture retained its original chart location and a known axis estimate of 10 AU. |
| Persistence and recovery | The same protocol revision and two observation values reopened after restart. A four-way edit race committed once and returned three conflicts. Existing jobs recovered after an interrupted lease and rejected a late update after cancellation. Both databases returned byte-identical evidence ZIPs after restart. DOCX contained the computed calibration result. |
| Authorization | The isolated PostgreSQL migration applied in order. The local advisors reported zero findings. Public PostgREST roles could access neither lab tables nor lab RPCs. A foreign workspace and a different project were denied. Reviewers and contributors were subject to their respective write and review limits. |
| Browser | At desktop size, created an experiment, switched identities for independent design review, preserved an amended observation and followed a graph edge to revision 7. At 375 px, created a mixed-unit formulation, confirmed all four table columns fit and previewed its 20 g result. |

### Measured latency

Local macOS host with 24 synthetic project records, four batches of eight simultaneous requests per endpoint, and the production-mode Python ingress. Times include HTTP and database overhead. PostgREST ran in the isolated local Supabase stack. These are fixture timings for this host.

| Operation | SQLite p50 / p95 | Local PostgREST p50 / p95 |
| --- | ---: | ---: |
| Reopen an experiment | 5.82 / 6.93 ms | 25.94 / 31.16 ms |
| Build bounded graph view | 19.33 / 21.96 ms | 31.50 / 40.70 ms |

The graph reads the current revision set with one scoped join, then builds a bounded evidence view. Synthetic mass, calibration and chart fixtures validate the tested arithmetic and source chain. Live provider accuracy, deployed latency and regulated use remain separate validation work.
