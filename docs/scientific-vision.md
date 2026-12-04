# Figure Intelligence

Open a completed **Scientific Report** and select **Figure Intelligence**. Choose an authorized PDF, JATS figure, or uploaded PNG or JPEG attached to the report. Open a cataloged image or select a region on its original PDF page. The saved record retains the source digest, available caption and figure number, page and PDF coordinates, and a separate digest for the rendered pixels.

- **Structures** shows a source crop beside the RDKit reconstruction. Enter SMILES directly or edit the drawing in Ketcher. Optional local recognition offers a single crop, automatic whitespace segmentation or up to six manually selected crops. Review connectivity and visible stereochemistry before attaching a structure to the report. Optional PubChem and ChEMBL lookup sends the InChIKey through the existing public registry integrations.
- **Digitize graph** accepts linear or logarithmic calibration and multiple series for line graphs and scatter plots. Calibrate two printed ticks per axis, then select or enter each point and correct its position as needed. Prefer an available original dataset. CSV and JSON estimates retain the original units, source pixels, and PDF coordinates when available. Estimates stay in their own history and outside experimental measurements and quantitative comparisons.
- **Interpretation** can suggest a layout category and return verbatim, source-linked caption or nearby text excerpts. Authorize the selected pixels and excerpts each time the job is submitted or retried. Every suggestion requires review. Scientific findings, structures, measurements and image-derived values are outside this endpoint's response schema.
- **Review history** keeps structure edits, source confirmation, rejections and digitization revisions. Figure evidence exports include locators and the rendered image digest. The report's **Chemistry** tab and report JSON include explicitly attached structures.

## CPU-first setup

Start Express and the private FastAPI service with the [Scientific Report startup commands](scientific-processing.md). The full Python requirements provide PDFium and RDKit. Prepare optional CPU recognition separately using Python 3.13 and the pinned [DECIMER printed checkpoint](https://zenodo.org/records/8300489), which has its own CC BY 4.0 license. The installer checks the ZIP hash and extracts only the approved printed-model files. Keep the checkpoint in a trusted, read-only directory during deployment.

```sh
cd scientific-service
python3.13 -m venv .venv-recognition
.venv-recognition/bin/pip install -r requirements-recognition.txt
curl --fail --location 'https://zenodo.org/record/8300489/files/models.zip' --output /tmp/scrapetx-decimer-models.zip
.venv-recognition/bin/python install_decimer_model.py /tmp/scrapetx-decimer-models.zip "$PWD/.vision-models"
export SCIENTIFIC_RECOGNITION_PYTHON="$PWD/.venv-recognition/bin/python"
export SCIENTIFIC_RECOGNITION_HOME="$PWD/.vision-models"
.venv/bin/python -m uvicorn scrapetx_science.app:app --host 127.0.0.1 --port 8787 --limit-concurrency 8 --no-access-log
```

Set `SCIENTIFIC_SERVICE_TOKEN` in the FastAPI and Express environments before startup. Use absolute paths for both recognition variables in the FastAPI environment. The optional interpreter runs as a separate local child from the recognition-enabled FastAPI deployment. For container use, build that optional environment into a private derivative of the existing science image, install the checkpoint outside the image or mount it read-only, and retain the private service connection. The regular image can run without the recognition environment. [Dependency audit and licenses](scientific-vision-design.md)

The CPU check ran on Apple Silicon with 16 GB system RAM. Allow approximately 4 GiB for a recognition-enabled service with one active recognition child and higher limits if concurrent PDF processing is expected. The model starts on demand in the child. Cold runs on the fixtures took 39–47 seconds and peak observed child RSS was 2.45 GiB. Each job may process up to six regions under an 82-second service wall limit. The Linux child also applies a virtual address-space limit. The browser editor loads a separate Indigo WebAssembly worker only when opened. A SMILES form remains available if the editor or optional recognition is unavailable.

## Storage and API

The [figure migration](../supabase/migrations/20261203150947_scientific_figure_intelligence.sql) extends the jobs kind and report-parent constraints. Figure jobs reuse the existing workspace authorization, cancellation, retry and lease mechanisms. SQLite uses the same schema and resolves figures by workspace, project and report. The migration was exercised only on an isolated local Supabase stack. The original upload paths and private storage requirements remain in the [Scientific Report guide](scientific-processing.md). To refresh figure metadata in a source processed before Phase 3, process that authorized source again and use the new source record in a report.

All browser API paths below are relative to `/api/scientific`. Use the same workspace capability and project header as the parent report. Crop coordinates are fractions from the top-left corner of the page and use `[left, top, right, bottom]`.

| Method and path | Contract |
| --- | --- |
| `GET /status` | `figureIntelligence` indicates PDF region, recognition and interpretation availability. |
| `GET /jobs/:reportId/figures` | Scoped job list with source metadata and verified structure summaries. |
| `POST /jobs/:reportId/figure-preview` | `documentId`, PDF `fileId` and one-based `page`. Returns an authenticated PNG with `X-Figure-Page-Count`. |
| `POST /jobs/:reportId/figures` | `documentId` and cataloged `figureId`, or authorized PDF `fileId`, `page` and `region`. Optional `classification`, `mode` (`prepare`, `recognize`, `interpret`), `segmentation`, `regions`, `fresh` and `shareWithAi`. Interpret requires explicit consent. Returns the existing asynchronous job envelope. |
| `PATCH /jobs/:figureId/structures` | Current integer `revision`, optional `structureId`, proposed `smiles`, label, note, optional registry lookup, and `status`. `human-verified` requires `confirmSource`. Unassigned stereo additionally requires `confirmUnassigned`. `attach` includes a verified structure in the report. Stale revisions return 409. |
| `POST /jobs/:figureId/structure-comparison` | `structureId` and `comparisonSmiles`. Returns chirality-aware Morgan Tanimoto similarity with figure evidence. |
| `PATCH /jobs/:figureId/digitizations` | Current `revision`, `axes.x` and `axes.y` with `scale`, `unit`, and two `{x,y,value}` anchors each. `series` contains named sets of `{x,y}` image positions. Coordinates are fractional with a top-left origin. Returns the saved estimate revision. |
| `GET /jobs/:figureId/files/:fileId` | Private original view (`vision-original`), reconstructed SVG (`structure-:id`), or the same structure with `.mol` or `.sdf`. SDF includes source digests, source coordinates when available, and the verification status. |

FastAPI uses the existing private bearer secret. `POST /v1/render-figure` accepts one validated PDF plus `page` and `region`. `POST /v1/recognize-figure` accepts an approved rendered PNG as base64 plus `segmentation` and optional `regions`. `POST /v1/molecule` adds details with `details: true`. `POST /v1/compare-molecules` accepts `first` and `second` SMILES. Original bundles remain limited to 8 MiB, PDF page numbers to 60, image previews to 975 KiB and AI submissions to 450 KiB per selected figure. Digitization allows up to six series and 600 points per revision. The private service uses bounded workers, timeouts and file validation.

## Reproduce verification

```sh
npm test
npm run build
npm run verify:production
npm run verify:scientific
node scripts/benchmark-figure-digitization.mjs
(cd scientific-service && .venv/bin/python -m unittest discover -s tests -v)
(cd scientific-service && .venv/bin/python benchmark_vision.py)
```

The final recognition run matched both synthetic structures and the one assigned stereocenter. The four-compound published fixture matched all four reference InChIKeys in automatic and manual modes. Automatic segmentation found 2/2 synthetic regions and 4/4 licensed regions at intersection-over-union of at least 0.5. Mean IoU was 0.988 and 0.964 respectively. An initial run with printed labels still included also found all four panels but matched zero structures. The final workflow preserves both the original region and the model's tighter crop. [Sources, hashes and ground truth](../fixtures/scientific/vision/README.md)

The four known positions in the synthetic vector PDF had numerical error below `5e-12` at exact coordinates. Eleven manually marked points on the published GISTEMP graph averaged `0.00167 °C` absolute Y error against the accompanying table, with maximum `0.00585 °C`. X averaged `0.0494` years and reached `0.1142` years maximum. These checks measure the supplied fixtures, calibration choices and selected markers. There is one licensed compound panel and no assigned stereocenter in the licensed panel.

The release checks passed 284 Node tests, 13 Python tests, the production build and smoke test, and isolated integration runs for SQLite and Supabase. Browser checks covered source crop rendering, calibrated graph storage, local recognition, Ketcher round-tripping in production and development, review and report attachment, export and cancellation. The live registry check returned PubChem CID 2519 and ChEMBL CHEMBL113 for caffeine. A retry after an initial provider capacity error returned a valid line-graph layout, one verified caption excerpt and a usage record from Gemini for the synthetic PDF. The consent flow was also covered by fixture-based tests.

Caption-based classes and AI layout suggestions require review. Printed labels, low resolution, overlapping panels and uncommon notation can reduce recognition accuracy. Known reaction schemes, 3D depictions, polymers and Markush structures are outside the recognition workflow. Digitization expects a single two-axis coordinate system per crop. Automatic digitization, reaction recognition, automated meta-analysis and knowledge graphs remain future work.
