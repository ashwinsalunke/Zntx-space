# Scientific Report

In Scientific Report, add an authorized source, inspect the extracted data, and build a report from up to four processed sources and three molecular calculations. The Project selector determines where new scientific jobs appear. The evidence control on a reading or graph point opens the original excerpt or table row. A reading from a PDF also shows the page and region where available. The report supports CSV observations and a JSON bundle with source metadata, provenance and review decisions.

The [Research intelligence guide](scientific-intelligence.md) covers analysis from a completed report, study screening, evidence review, optional embeddings and the additional Supabase migration.

The [Figure Intelligence guide](scientific-vision.md) covers PDF region rendering, structure recognition and editing, source-reviewed report attachments, and graph digitization.

The [Scientific Statistics guide](scientific-statistics.md) covers dataset preparation, statistical and pharmaceutical methods, source-linked plots, and reproducible exports from a completed report.

The [Scientific Knowledge Graph guide](scientific-knowledge-graph.md) covers source-linked entities and relationships, reviews, snapshots, and graph-assisted research from a completed report.

## Local startup

Set up the main FastAPI application with Node.js 22.13+ and Python 3.13. The full scientific environment adds layout-aware PDF extraction and RDKit. Minimal scientific requirements support JATS, CSV, TSV and supplied figures. On Windows, use WSL2 or Docker. [Python backend setup](python-backend.md#local-development)

```sh
python3.13 -m venv scientific-service/.venv
scientific-service/.venv/bin/pip install -r scientific-service/requirements-full.txt
SCRAPETX_RUN_SCIENCE=1 npm run dev
```

Open [Scientific Report on port 5173](http://127.0.0.1:5173/scientific-report). Set `SCRAPETX_VITE_PORT` to use another Vite port. For a built application, run `npm run build` followed by `SCRAPETX_RUN_SCIENCE=1 npm start` and open [Scientific Report on port 5180](http://127.0.0.1:5180/scientific-report).

## Private deployment

Expose the main FastAPI application to browsers through the configured HTTP origin. Run the processor on loopback, on the isolated container network as `scientific-service`, or at its existing authenticated HTTPS endpoint. Keep both application services attached to the same durable volume. FastAPI owns scientific job state, report assembly, and molecule execution. It calls the private JavaScript adapters for document, figure, and analysis execution. The scientific processor remains stateless. [Processor Dockerfile](../scientific-service/Dockerfile)

```sh
docker build -t scrapetx-science scientific-service
```

For a container deployment, connect the two application services to the processor on the private network and keep port 8787 private. Set a shared bearer secret through your platform’s secret manager and configure the private service URL. CPU, memory and process limits at the container level provide additional protection for native parsing. A small install can allocate two CPU cores and approximately 2.5 GiB of memory to the processor.

| Variable | Applies to | Purpose |
| --- | --- | --- |
| `SCIENTIFIC_SERVICE_URL` | FastAPI and Express | Origin for the processor. Allowed values include loopback HTTP, isolated Docker host `scientific-service`, and HTTPS origins. |
| `SCIENTIFIC_SERVICE_TOKEN` | FastAPI, Express and processor | Shared random secret of 32–128 characters from `A–Z a–z 0–9 _ -`. |
| `SCIENTIFIC_STORAGE` | FastAPI and Express | `sqlite` by default. Set `supabase` to store job state and results in Postgres. |
| `SCIENTIFIC_DATA_DIR` | FastAPI and Express | Private absolute directory on a persistent volume. Defaults to `.data/scientific`. Original uploads are stored here in both storage modes. |
| `SUPABASE_URL` | FastAPI and Express | Existing project origin. Required for Supabase scientific storage. |
| `SCIENTIFIC_SUPABASE_SECRET_KEY` | FastAPI and Express | Server-only Supabase secret API key beginning with `sb_secret_`. Used in `supabase` storage mode. |
| `AI_PROVIDER`, `AI_MODEL`, `AI_API_KEY` | FastAPI and Express | Existing server settings. Scientific multimodal extraction uses the native Google adapter when configured and requires consent for each report that shares source content. |
| `SCIENTIFIC_PYTHON` | Verification script | Optional absolute path to Python for the two-service integration test. Defaults to `scientific-service/.venv/bin/python`. |

For Supabase scientific storage, apply the [scientific jobs migration](../supabase/migrations/20261203074735_scientific_processing_jobs.sql) after the original workspace migration. The scientific tables grant access only to the server role. Both app services scope reads and job operations to the existing browser workspace capability and validate project ownership when admitting work. Use a private secret in server configuration. [Supabase API keys](https://supabase.com/docs/guides/getting-started/api-keys)

Back up the scientific job database or table and the matching originals directory together. Scientific records use this separate backup path. Originals and extracted text can contain private data. Restrict volume access and use your deployment’s encryption and retention settings. In a Supabase deployment, derived text and scientific results are stored in that configured project.

## Extraction and verification

- **JATS XML** provides article sections, table cells, figure captions and available bibliography entries. Europe PMC imports only through the open-access XML endpoint for a valid PMC identifier. A supplied JATS file takes precedence over an accompanying PDF. Supply referenced image files with matching names to show their previews.
- **Datasets** retain their file digest, original row and column, and CSV or TSV line location. For normalized readings, use a header with `metric`, `value` and `unit`. Optional fields include `label`, `kind`, `uncertainty`, `uncertainty_type`, `lower`, `upper`, `confidence_level` and columns such as `condition:Temperature`. Wide tables with recognizable headers such as `Mass [mg]` also work.
- **PDFs** provide bounded layout extraction of text, ruled tables, embedded image regions and captions. Heuristic cell boundaries and caption associations need a manual source check. Selectable text gives the best coverage. Scanned pages, vector plots without extractable image regions, complex merged tables and nonstandard datasets can yield partial results.
- **Measurements** retain the original unit and reported comparator. The extraction keeps measured, calculated, predicted, digitized and unspecified classifications separate. Exact, source-matched scalars with a unit are eligible for graphs. Bounds and approximations stay in the data table. A manual check records a source match or rejection without editing the extracted value.
- **Chemistry** uses sanitized SMILES and deterministic RDKit 2D coordinates and SVG. PubChem requests reuse the compound and ChEMBL identity lookup. Calculated properties retain the input structure digest, algorithm and source record.
- **Optional AI** sends at most 12 short, selected excerpts and up to two eligible figure previews when explicitly authorized. Quantities must match literal text from the supplied excerpt, and each proposal requires review. Image-only labels appear beside the source figure for inspection. All plotted observations come from table or dataset values, or text proposals checked against the source by the user. [Gemini image inputs](https://ai.google.dev/gemini-api/docs/image-understanding), [structured output](https://ai.google.dev/gemini-api/docs/structured-output)

The service accepts up to eight files and 8 MiB combined. PDF processing covers up to 60 pages. Each document retains up to 24 tables, 24 figure records and 300 candidate measurements within the result budget. There are two active jobs per runner, up to four queued or active jobs per workspace, and up to three attempts per job. Admission limits also bound retained originals and records. Keep the workspace capability and storage volume together when migrating a deployment.

Identical inputs reuse an existing job in the same project. Source file names participate in multi-file cache keys so JATS graphic associations stay reproducible. Report reuse includes the selected sources, AI sharing mode and extraction configuration. A canceled or interrupted job can be retried from its original inputs. Retrying a report that used AI requires consent again and can cause another provider call.

## Verify an installation

```sh
scientific-service/.venv/bin/pip install -r scientific-service/requirements-test.txt
(cd scientific-service && .venv/bin/python -m unittest discover -s tests -v)
(cd scientific-service && .venv/bin/python benchmark.py)
npm test
npm run verify:scientific
npm run build
npm run verify:production
```

Set `SCIENTIFIC_STAGING_DIR` to a disposable Supabase CLI work directory to run the same integration against local PostgREST. Use a separate stack with free loopback ports. Copy the repository migrations into that work directory and run `supabase start --workdir <directory>`. The script reads the local connection settings internally and uses only synthetic documents. It checks browser-role denial, workspace and project scope, cancelling a leased job, stale-write rejection and recovery of an expired lease. Stop the disposable stack after testing.

The December 3 stabilization benchmark matched all 16 expected readings, all 16 exact numerical values and source locators, and all four expected missing values across PDF, JATS, CSV and TSV fixtures. Median local parsing was under 5 ms per small fixture, with no external provider requests. These results measure the supplied fixtures. Complex documents and remote extraction require separate evaluation.

Europe PMC uses up to three attempts in a shared 15-second budget, with exponential backoff and bounded `Retry-After` handling. A December 3 live XML request reached the deadline with three timeouts and zero received HTTP headers. The app reports the failed source and still returns successful metadata from other providers when available. Valid matching open-access XML is cached for ten minutes. Upload an authorized copy when a source is unreachable.

With `BACKEND_TEST_PYTHON=1`, the scientific end-to-end check starts the Python ingress, Express and the scientific processor. It verifies persistence after restarting both application services. To try the workflow in a browser, upload both fixture files, choose the processed document in the report builder, then select **Graphs** and click a point. [JATS fixture](../fixtures/scientific/optical-standards.xml) · [CSV fixture](../fixtures/scientific/calibration.csv)

## Next phases

Reaction recognition, automated graph digitization, and automatic study screening and pooling are future work. The Statistics tab supports reviewer-screened meta-analysis and the Knowledge Graph tab links bounded report evidence. Supplemental acquisition uses explicitly supplied files. Originals remain on the app volume. Before scaling to multiple scientific workers, move originals to private shared object storage and implement distributed admission control.
