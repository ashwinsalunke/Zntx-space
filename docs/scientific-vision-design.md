# Scientific Vision and Chemical Intelligence

## Repository audit and decisions

The Phase 1 process already separates FastAPI native work from Express, verifies original digests, scopes durable jobs by workspace and project, and preserves JATS and PDF evidence locations. PDF previews use pdfplumber and its PDFium renderer. The current extraction matches embedded raster images to captions and keeps unmatched captions. A selected page region can use the same renderer for vector content. The reporting and intelligence modules already distinguish inferred readings and supplied measurements, which lets figure estimates stay isolated from the comparison engine.

| Candidate | Compatibility and licensing | Decision |
| --- | --- | --- |
| [DECIMER 2.8.1](https://pypi.org/project/decimer/2.8.1/) | MIT Python code. The [printed checkpoint on Zenodo](https://zenodo.org/records/8300489) is CC BY 4.0. The 299 MB archive is separate from TensorFlow and OpenCV. This release lazily loads a selected model on CPU. | Use the printed model in a single, optional CPU worker. Bundle neither weights nor TensorFlow in the base app. Measure cold and warm inference separately. |
| [MolScribe](https://github.com/thomas0809/MolScribe) | MIT code and MIT-labeled [checkpoints](https://huggingface.co/yujieq/MolScribe). Its official checkpoint is about 1.13 GB and the PyPI release pins NumPy below 2 and older PyTorch ecosystem packages. | Keep it out of the default deployment. Its atom-and-bond outputs could justify a future comparison on the same licensed corpus. |
| [RxnScribe](https://github.com/thomas0809/RxnScribe) | MIT code and [MIT-labeled weights](https://huggingface.co/yujieq/RxnScribe). Its reaction-oriented prediction has separate inference dependencies. | Defer reaction parsing alongside other reaction research features. Caption-based reaction classification remains useful. |
| [Ketcher 3.12.0](https://github.com/epam/ketcher/releases/tag/v3.12.0) | Apache-2.0 editor, with standalone WebAssembly and React 19 support in the pinned package. Its browser bundle is substantial. | Lazy-load standalone drawing and local editing. Revalidate edited structures with RDKit server-side. |
| [OpenCV](https://opencv.org/license/) | OpenCV 4.5+ code is Apache-2.0. CPU binarization and projections are useful for clean white-space separated compound panels. It has no weights in this use. | Use it via the optional recognition environment. Retain manual crop and region entry in the base application. |

## Interfaces and data

- Extend document figure metadata with caption-based candidate class, figure number, rendered image digest and dimensions. Keep source file and locator alongside a separately digested bitmap. Older documents can still be opened. Standalone authorized PNG and JPEG sources enter the same document flow.
- Add `GET /api/scientific/jobs/:reportId/figures` to list figure jobs. `POST /api/scientific/jobs/:reportId/figure-preview` renders a page of a PDF already attached to the report. `POST /api/scientific/jobs/:reportId/figures` submits an original figure or an explicitly selected crop, with optional recognition or consented interpretation. Figure jobs use the current polling, cancellation, retry and idempotency contracts.
- Add revision-checked structure and digitization edits under `/api/scientific/jobs/:figureId/`. A structure revision preserves the supplied SMILES, canonical RDKit identity, crop, reviewer decision and comparison information. Only explicitly confirmed structures appear in the report's verified list. Registry matches remain separate from source-image verification.
- Keep all digitized coordinates and results inside the figure job. Two pixel anchors per axis and linear or logarithmic projection produce estimated points. The measured-data pipeline and quantitative comparisons continue to consume source readings only.
- Postgres extends the existing job kind and parent constraints. SQLite uses the existing column layout. The existing private file routes serve generated figure PNG and RDKit SVG. The database migration is for local staging during this phase.
- Gemini receives selected pixels and bounded supplied excerpts only with explicit per-job permission. It may propose figure layout categories and return literal anchored source excerpts. It does not supply numerical readings, chemical bonds or scientific conclusions.

## Acceptance checks

Test vector-region rendering, all supported caption classes, authentic source digests, recognition segmentation and unsupported structures, RDKit identity and stereochemistry, report linking, workspace isolation, provider unavailability, restricted retries and accurate digitization geometry. Benchmark synthetic and licensed publication images separately, including cold CPU wall time and memory. Keep all existing tests, production checks and the separate branch. Apply no hosted migrations.
