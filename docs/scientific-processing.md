# Scientific Report

In Scientific Report, add an authorized source, inspect the extracted data, and build a report from up to four processed sources and three molecular calculations. The Project selector determines where new scientific jobs appear. The evidence control on a reading or graph point opens the original excerpt or table row. A reading from a PDF also shows the page and region where available. The report supports CSV observations and a JSON bundle with source metadata, provenance and review decisions.

The [Research intelligence guide](scientific-intelligence.md) covers analysis from a completed report, study screening, evidence review, optional embeddings and the additional Supabase migration.

The [Figure Intelligence guide](scientific-vision.md) covers PDF region rendering, structure recognition and editing, source-reviewed report attachments, and graph digitization.

## Local startup

Use Node.js 22.13+ and Python 3.11+ on macOS or Linux. On Windows, the scientific service can run in WSL2 or Docker. The full Python setup adds layout-aware PDF extraction and RDKit. The minimal requirements support JATS, CSV, TSV and supplied figures.

```sh
npm ci
python3 -m venv scientific-service/.venv
scientific-service/.venv/bin/pip install -r scientific-service/requirements-full.txt

export SCIENTIFIC_SERVICE_URL=http://127.0.0.1:8787
export SCIENTIFIC_SERVICE_TOKEN="$(openssl rand -hex 32)"
npm exec -- concurrently -k -n science,api,web \
  "cd scientific-service && .venv/bin/python -m uvicorn scrapetx_science.app:app --host 127.0.0.1 --port 8787 --limit-concurrency 8 --no-access-log" \
  "node --watch server/index.js" \
  "vite --host 127.0.0.1"
```

Open [Scientific Report on port 5173](http://127.0.0.1:5173/scientific-report). If you use another Vite preview port, add `--port YOUR_PORT --strictPort` to the Vite command. Vite proxies Express on port 5180.

If you already run the application, restart its Express process with the same service URL and token. For a built application, keep Uvicorn running with the settings above, then run `npm run build` and `npm start`. Open [Scientific Report on port 5180](http://127.0.0.1:5180/scientific-report).

## Private deployment

Expose only the existing Express application to browsers. Run Uvicorn on the same host’s loopback interface, on an isolated container network with hostname `scientific-service`, or behind an authenticated HTTPS endpoint. Keep one Express scientific job runner attached to a durable volume. The science service remains stateless. The included [Python Dockerfile](../scientific-service/Dockerfile) builds the full processor with a non-root runtime user.

```sh
docker build -t scrapetx-science scientific-service
```

On a container deployment, connect it to the Express container over the private network without publishing port 8787. Set a shared bearer secret through your platform’s secret manager and set the app URL appropriately. CPU, memory and process limits at the container level provide additional protection for native parsing. A small install can allocate two CPU cores and approximately 2.5 GiB of memory to the processor.

| Variable | Applies to | Purpose |
| --- | --- | --- |
| `SCIENTIFIC_SERVICE_URL` | Express | Origin for the processor. Allowed values include loopback HTTP, isolated Docker host `scientific-service`, and HTTPS origins. |
| `SCIENTIFIC_SERVICE_TOKEN` | Express and FastAPI | Shared random secret of 32–128 characters from `A–Z a–z 0–9 _ -`. |
| `SCIENTIFIC_STORAGE` | Express | `sqlite` by default. Set `supabase` to store job state and results in Postgres. |
| `SCIENTIFIC_DATA_DIR` | Express | Private absolute directory on a persistent volume. Defaults to `.data/scientific`. Original uploads are stored here in both storage modes. |
| `SUPABASE_URL` | Express | Existing project origin. Required for Supabase scientific storage. |
| `SCIENTIFIC_SUPABASE_SECRET_KEY` | Express | Optional server-only Supabase secret API key beginning with `sb_secret_`. Use only when scientific storage is `supabase`. |
| `AI_PROVIDER`, `AI_MODEL`, `AI_API_KEY` | Express | Existing server settings. Scientific multimodal extraction uses the native Google adapter when configured, and its consent is scoped to each report. |
| `SCIENTIFIC_PYTHON` | Verification script | Optional absolute path to Python for the two-service integration test. Defaults to `scientific-service/.venv/bin/python`. |

For Supabase scientific storage, apply the [scientific jobs migration](../supabase/migrations/20261203074735_scientific_processing_jobs.sql) after the original workspace migration. Keep the project’s current workspace settings. The new table grants access only to the server role. Express scopes reads and transitions by the existing browser workspace capability and validates project ownership when admitting work. Use a private secret in server configuration. [Supabase API keys](https://supabase.com/docs/guides/getting-started/api-keys)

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

The scientific end-to-end check starts real Express and FastAPI processes, uses disposable SQLite and synthetic data, and verifies persistence after restarting Express. The Node tests mock outbound AI and Supabase HTTP calls. To try the workflow in a browser, upload both [optical-standards.xml](../fixtures/scientific/optical-standards.xml) and [calibration.csv](../fixtures/scientific/calibration.csv), choose the processed document in the report builder, then select **Graphs** and click a point.

## Next phases

Reaction recognition, automated graph digitization, automated meta-analysis and knowledge graphs are future work. Supplemental acquisition uses explicitly supplied files. Originals remain on the app volume. Before scaling to multiple scientific workers, move originals to private shared object storage and implement distributed admission control.
