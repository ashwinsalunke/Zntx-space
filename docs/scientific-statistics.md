# Scientific Statistics

Open a completed **Scientific Report**, select **Statistics**, and add a CSV or TSV file you have permission to analyze. You can also import exact measurements from a document attached to that report. Choose a method, match each field to a column, and run the analysis. Saved runs belong to the report and can be reopened from **Saved analyses**. Select an estimate or plot point to inspect the contributing observations, original file and line, or the source document location.

## Methods

| Capability | Included in Phase 4 | Scope |
| --- | --- | --- |
| Datasets and preprocessing | Immutable CSV/TSV copies and report measurement snapshots, file digests, source-row preview, archive and restore, exact filters, validation and explicit complete-case exclusion | UTF-8, one header, up to 512 KiB, 5,000 rows, 24 columns and 80,000 cells. Column names must be unique. Report imports keep exact source-matched or human-verified measured values with units. |
| Descriptive statistics | Sample size, mean, median, quartiles, range, sample standard deviation and a 95% Student t interval for the mean | Optional grouping. The interval assumes independent observations. |
| Hypothesis testing | Two-sided Welch, paired and one-sample t-tests with effect estimates, confidence intervals, degrees of freedom and p-values | The result records or describes the contrast. Paired tests use the second measurement minus the first within each row. One-sample tests estimate the difference from the supplied reference. |
| ANOVA and regression | Classical one-way ANOVA with eta squared, simple ordinary least squares with fitted mean intervals and residual RMSE | One factor or one predictor. Review the assumptions before drawing inferences. |
| Dissolution and release | Zero-order, first-order, Higuchi and Korsmeyer–Peppas fits with observed-scale fit statistics and per-model row evidence | Single cumulative percent profile. Fits can cover different sets of observations. Korsmeyer–Peppas evaluates positive times through 60% release. |
| Calibration | Unweighted linear calibration, fitted mean interval and an optional concentration estimate within the standards’ range | The inverse estimate is a point estimate. Assay acceptance, weighting and inverse prediction intervals require a separately validated method. |
| Stability | Observed trend, supplied specification limits and observations outside those limits | Single series. Shelf-life estimation and batch pooling remain outside the validated scope. |
| Pharmacokinetics | Observed Cmax and Tmax, linear trapezoidal AUC over sampled times, eligible post-peak terminal fit, apparent half-life and extrapolated area | Single noncompartmental profile. The terminal fit uses 3–8 samples. Review extrapolated share and fit warnings. |
| Reviewed systematic review and meta-analysis | Explicit screening history with original sources, reviewer reasons, risk-of-bias records, fixed-effect inverse variance or DerSimonian–Laird random effects with modified Hartung–Knapp intervals, Q, I² and forest plot | Pool a common outcome, comparison context and effect measure, with one estimate per independent cohort and study source. Compatibility and review completeness depend on reviewer judgment. |
| Graphs, reports and exports | Keyboard-accessible points with exact row evidence, fitted lines and intervals, a plotted-value table, persisted reports and a reproducible ZIP | Large plots show a deterministic subset. Computations and export retain all analyzed rows. |
| ScrapeTx AI interpretation | Optional Gemini ordering of vetted, metric-linked explanations after explicit consent | Sends aggregate estimates, their intervals and fixed descriptions. The displayed numbers and explanation text come from the saved local computation and an allowlist. |

For a CSV variable with one unit, supply that unit in the analysis form or use `y_unit` (or `unit`) and `x_unit` columns. Keep numeric cells as decimal or scientific notation and put unit strings in separate cells. Mixed units are rejected. Apply up to four exact filters to isolate a comparable group of rows. For report imports, filter to one metric and one recorded study condition. Missing values (`NA`, `N/A`, `null`, and empty cells) can stop the analysis or be excluded with their row positions recorded. A new dataset version comes from a modification of the original input; previously saved results continue to refer to their original values.

For a reviewed synthesis, map study ID, independent cohort ID, outcome, comparison context, effect measure, estimate, standard error, HTTPS source, screening decision, decision reason and risk-of-bias judgment. Use `include`, `exclude` or `review` in the decision column. Risk judgments for included rows use `low`, `some concerns`, `high` or `unclear`. Supply mean differences (MD) on a common unit, standardized mean differences (SMD), or effects and standard errors on the log scale (logRR, logOR, logHR). Ratio results and intervals are displayed on the ratio scale. The source link locates the reviewer-supplied evidence. The app retains unresolved and excluded entries in the screening record. [Synthetic screening fixture](../fixtures/scientific/statistics/screened-studies.csv) · [Cochrane Handbook chapter 10](https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-10)

Version 1 uses the existing workspace capability and project model. Original data and report snapshots remain in the configured statistics store. No search or model call occurs during dataset upload, validation, computation, charting, or export. Scientific computations use local Pandas, NumPy, SciPy and Statsmodels. [Welch test](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.ttest_ind.html) · [Statsmodels OLS](https://www.statsmodels.org/stable/generated/statsmodels.regression.linear_model.OLS.html) · [NumPy trapezoidal integration](https://numpy.org/doc/stable/reference/generated/numpy.trapezoid.html) · [FDA ICH Q1E stability guidance](https://www.fda.gov/regulatory-information/search-fda-guidance-documents/q1e-evaluation-stability-data)

## Run and deploy

```sh
npm ci
python3.13 -m venv backend/.venv
backend/.venv/bin/pip install -r backend/requirements.txt
python3.13 -m venv scientific-service/.venv
scientific-service/.venv/bin/pip install -r scientific-service/requirements-full.txt
SCRAPETX_RUN_SCIENCE=1 npm run dev
```

`requirements-full.txt` includes the statistics dependencies. If you already have the rest of the scientific environment, install `requirements-statistics.txt` and restart the processor. The lightweight processor still supports its existing functions, and reports a setup error if Statistics is invoked without its scientific libraries. The built application uses the same FastAPI and private processor configuration. The standard Compose build includes the full statistics environment. [Backend startup, secrets and rollback](python-backend.md)

- **Local SQLite.** Dataset and analysis artifacts are created under `SCIENTIFIC_DATA_DIR` in `statistics.sqlite`. Back it up together with the workspace and scientific job databases and original files. Keep the full Docker volume or a consistent SQLite backup.
- **Supabase.** Apply the additive statistics migration in timestamp order after the existing report, vector and figure migrations. It adds a workspace-and-report-scoped artifact table with forced RLS, explicit browser-role revocations and a server-only PostgREST connection. The existing `SCIENTIFIC_STORAGE=supabase` and `SCIENTIFIC_SUPABASE_SECRET_KEY` settings select it. Verify on isolated staging and back up the destination before an approved hosted rollout. [Statistics migration](../supabase/migrations/20261204180139_scientific_statistics_artifacts.sql)
- **Worker limits.** One numerical subprocess can execute at a time in the private processor. FastAPI admits one operation per workspace and at most two in flight, including optional interpretation. Repeating a successful analysis with the same dataset, specification and engine version reuses it. Cancel disconnects the worker request. An analysis that has already entered its save step may still appear in Saved analyses. The store allows up to 10 datasets and 24 analyses per report with additional workspace and deployment limits. Archived versions retain evidence and count toward capacity.
- **Gemini.** Use the existing server settings `AI_PROVIDER=google`, `AI_MODEL`, and `AI_API_KEY` for optional interpretation. A saved interpretation is reused. Charges depend on the deployment and provider, and failed attempts can incur costs. Numeric calculation has zero AI calls. The current Gemini contract was verified with controlled responses.
- **Rollback.** The existing Express rollback can read the preexisting scientific workflows and reports. Statistics is owned by FastAPI. Preserve the statistics table or local file so artifacts remain available when FastAPI is restored.

## API and reproducibility

Public Statistics endpoints start at `/api/scientific/statistics/{reportId}` on FastAPI. Use the workspace token and the existing project context. Dataset and analysis IDs resolve only within that completed report.

| Endpoint relative to report | Contract |
| --- | --- |
| `GET /` | Dataset and analysis summaries and the upload size limit |
| `POST /datasets` | Upload `{source:"upload",name,data,authorized:true}` with base64 content, or import `{source:"document",documentId}` |
| `GET /datasets/{id}` · `PATCH /datasets/{id}` | Source metadata and preview. Patch `{archived:true}` or `{archived:false}` |
| `GET /datasets/{id}/rows/{index}` | Original cells and location for a zero-based observation |
| `POST /analyses` | Run `{datasetId,spec:{method,columns,units,options,filters,missing}}`. Returns the persisted result or a cache hit |
| `GET /analyses/{id}` | Saved metrics, chart coordinates, preprocessing audit, and optional interpretation |
| `GET /analyses/{id}/export` | ZIP with original upload bytes, dataset, analysis, results CSV and checksum manifest |
| `POST /analyses/{id}/interpret` | Explicit `{shareWithAi:true}` requests an optional evidence-linked explanation |

The ZIP includes the engine version and dependency versions, method, mappings, options, original units and data, row locators, estimates, intervals, chart data and file hashes. `results.csv` includes the zero-based evidence indexes. The original upload is named `original-source.txt` to allow inspection in a text editor. `dataset.json` retains its original filename. Gemini interpretation is stored independently of the reproducible calculation.

To regenerate a result, unpack the bundle and run this from `scientific-service/` with the corresponding engine and dependency versions.

```sh
.venv/bin/python - /path/to/unpacked-bundle <<'PY'
import json
import sys
from pathlib import Path
from scrapetx_science.statistics_engine import analyze

folder = Path(sys.argv[1])
dataset = json.loads((folder / "dataset.json").read_text())
manifest = json.loads((folder / "manifest.json").read_text())
packet = {"headers": dataset["headers"], "rows": dataset["rows"],
          "sourceKind": dataset["source"]["kind"], "spec": manifest["spec"]}
print(json.dumps(analyze(packet), indent=2))
PY
```

## Validation and performance

On an Apple M4, the deterministic benchmark checked **32 reference values** across all 11 methods. Maximum absolute numerical error was **8.88 × 10⁻¹⁵** against the synthetic references. The benchmark used 5,000 rows for timings and zero external calls.

| Workload | Samples | Median | p95 |
| --- | ---: | ---: | ---: |
| Warm grouped descriptive statistics | 25 | 10.35 ms | 11.93 ms |
| Warm ordinary least squares | 25 | 9.00 ms | 9.36 ms |
| Ordinary least squares with a fresh Python subprocess | 10 | 678.85 ms | 732.71 ms |

Warm timings measure in-process calculation beginning with parsed rows. Fresh process timings also include interpreter and package startup, JSON transfer and worker limits. Database and network times are outside this benchmark. The fixtures cover expected outputs, evidence indexes, missing-data exclusion and rejection of incompatible studies. Clinical and regulatory methods require separate validation. [Synthetic profiles](../fixtures/scientific/statistics/profiles.csv) · [Benchmark](../scientific-service/benchmark_statistics.py)

The Phase 4 verification passed all 286 Node tests and 63 Python unit tests. The separately enabled pgvector integration passed on the disposable Supabase stack. Full-stack checks through FastAPI passed on SQLite and local Supabase, including exact source rows, report and workspace isolation, repeatable ZIP downloads and reopening after restart. A disconnect test verified that a cancelled analysis stops its upstream work and frees its workspace slot.

The production build, FastAPI and Express startup checks, compatibility harness and three-service ARM64 Docker startup passed. In the Docker browser, the calibration fixture returned 2.5 mg/L, the third plot point opened `profiles.csv` at line 4 by keyboard, and the analysis reopened after reloading. The report fit a 375-pixel viewport. The reviewed synthesis returned a pooled mean difference of 2 AU and retained the excluded study and its reason.

```sh
npm test
backend/.venv/bin/python -m unittest discover -s backend/tests -v
(cd scientific-service && .venv/bin/python -m unittest discover -s tests -v)
(cd scientific-service && OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 .venv/bin/python benchmark_statistics.py)
npm run build
npm run verify:backend
BACKEND_TEST_PYTHON=1 npm run verify:production
BACKEND_TEST_PYTHON=1 SCIENTIFIC_VERIFY_STATISTICS=1 npm run verify:scientific
BACKEND_TEST_PYTHON=1 SCIENTIFIC_VERIFY_STATISTICS=1 SCIENTIFIC_STAGING_DIR=/path/to/isolated-local-supabase npm run verify:scientific
```

## Production release requirements

- Apply and verify the migration on an approved production release. Phase 4 verification used a disposable local Supabase stack and a separate Docker test volume.
- Verify the configured live Gemini response and provider receipt on a consented synthetic workload before enabling interpretation for production users. The deterministic methods remain usable without Gemini.
- Recheck the existing Docker base-image advisories before release. The architecture audit recorded 10 high findings per Python image and 4 for Express at that scan. Phase 4's local scientific Python package audit reported no known advisories. [Architecture security findings](python-architecture-stabilization.md#dependency-audit)
- Use a single FastAPI gateway and an isolated processor with a private service token. A scaled deployment needs coordinated admission limits and workspace traffic controls.
