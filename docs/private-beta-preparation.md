# ScrapeTx controlled beta

This beta is for supervised researcher testing with public or synthetic data. ScrapeTx is research-use software. Its scientific outputs need independent review before use. The beta provides no validation for clinical decisions, regulated recordkeeping, or submission to a regulator.

## Run a local tester copy

1. Check out `codex/private-beta-preparation` and start Docker. Use a fresh volume for each controlled environment. The example below uses SQLite and the checked-in runtime settings with blank external AI, cloud database and library credentials. Keep this instance on loopback. The gateway, private compatibility service and processor use different trust boundaries.

   ```sh
   export SCRAPETX_INTERNAL_TOKEN="$(openssl rand -hex 32)"
   export SCIENTIFIC_SERVICE_TOKEN="$(openssl rand -hex 32)"
   export SCRAPETX_BIND=127.0.0.1 SCRAPETX_PORT=5456
   export SCRAPETX_RUNTIME_ENV=.env.example
   export SCRAPETX_DATA_VOLUME="scrapetx_beta_$(openssl rand -hex 4)"
   docker compose -p scrapetx-private-beta up --build --wait
   ```

2. Open **Getting started** at [the local beta](http://127.0.0.1:5456/getting-started). Choose a practice project, then select **Build practice project**. Local parsing, analysis and graph generation may take a few seconds. If setup is interrupted, reopen the copy and retry. Persistent job and content IDs allow the builder to reuse work.
3. Use the links on the finished project card to open its outputs. Follow the steps in the guide. **Reset demo** creates a fresh practice copy. Earlier copies remain available from the guide in the same tab. **Return to my workspace** returns to the browser's ordinary research workspace.
4. Submit feedback only if you choose. The form supports bugs, accuracy, citations, missing functionality, interface difficulties, feature ideas and satisfaction. Feedback is stored on the current browser origin with an optional rating and a submitted note. Download the JSON and review it before sharing it with the coordinator. Use the list in the guide to remove local submissions.
5. End a session with `docker compose -p scrapetx-private-beta stop` from the same configured shell. Keep the volume name for resuming or for a coordinated backup. The older test previews and their independent volumes can stay up on other ports.

Browser storage holds each practice workspace capability. A full page reload preserves that tab's practice copy. Duplicating a tab can copy its practice capability. Closing the tab or clearing its data can remove your access without deleting server records. Export work you need before leaving. An operator can retire the disposable beta volume under the agreed retention schedule.

## Independent researcher tasks

Give testers the task and the local link. Keep the expected checks with the coordinator until the trial ends. For a first run, use a fresh browser profile or tab, without configured AI keys. Record timings only if the tester agrees. Times and ratings below are things to measure during a trial, and this guide contains no participant results.

| Task | Tester instructions | Coordinator checks |
| --- | --- | --- |
| L1 · Literature and evidence | Build **From papers to evidence**. Describe what each guideline adds. In Study comparison, open the PRISMA-S evidence and find the original article. Export the report, then reopen it. | The two sources resolve to their correct DOIs. The sources report 27 PRISMA 2020 checklist items and 16 PRISMA-S reporting items. The selected statement matches the passage and original article. The export preserves the records. The exercise uses two selected excerpts. |
| F1 · Formulation review | Build **Formulation and release**. Open its formulation record and check how original masses became weight fractions. State the status of the formulation. | A draft record shows 2,000 mg and 18 g, a total of 20 g, and mass fractions of 10% and 90%. The synthesis of physical or clinical performance is outside the fixture. |
| F2 · Statistics and reproduction | Open the saved dissolution result and explain the time and cumulative release columns. Trace a chart point or fitted statistic to a source row. Review model limitations and download the analysis bundle. | Six rows are present, with time in minutes and cumulative release in percent. The zero-order rate is 4 percentage points per minute for these constructed observations. A row number and its original values agree with the CSV. The ZIP contains the inputs, result and manifest. A single idealized profile cannot establish a release mechanism. |
| C1 · Chemistry and provenance | Build **Molecules and their evidence**. Compare both molecular structures. Find their shared relationship in Knowledge Graph, inspect its citation and download the graph. | Caffeine and theobromine retain distinct InChIKeys and molecular formulas. Each class edge links to the published figure and a separate fixture row. The graph labels edges for human review. The JSON retains both structure records and both citations. |
| W1 · Isolate and reset | Make a small research project in the regular workspace. Build and reset a practice copy, reopen the earlier copy, then return to the regular project. | A fresh practice project has its own scope. The earlier copy reopens in the same tab. The regular project is still available with its saved data. |
| O1 · Onboarding and feedback | Explain when data leaves the app and how to inspect original evidence. Save a feedback entry, download it and remove the local entry. | The tester can identify local processing, public query providers, and external AI consent. The JSON only has the submitted category, note, optional rating and date. Removal affects the selected browser feedback entry. |

The public-source attribution and synthetic dataset instructions are in [practice project sources](../fixtures/beta/README.md).

### Researcher evaluation checklist

Record one line per task. Use a participant code only if necessary, along with browser/viewport, task ID and whether a first attempt succeeded. Keep research content and account identifiers out of the worksheet.

| Measure | Suggested recording |
| --- | --- |
| Completion | Independent, assisted, or blocked |
| Time | Seconds from first action to correct result, with interruptions recorded separately |
| Scientific correctness | Number of expected checks met, and the reason for each mismatch |
| Evidence traceability | Could the tester open the exact passage or row and identify the source? |
| Confusion | First point of hesitation, wrong turn, and the wording the tester expected |
| Failed workflow | Task, action, error/status, retry outcome, and whether data survived |
| AI cost | All practice runs use zero provider calls. For a separate approved live test, record available token usage and mark costs as estimated. Leave unavailable costs blank. |
| Satisfaction | Optional 1–5 rating and the tester's proposed improvement |

For an initial cohort, aim for at least four independent completions out of five on each core task, zero unauthorized access or data loss, and no untraceable results in the fixtures. Stop a run and investigate any privacy, isolation, missing-evidence or incorrect-value report before expanding the cohort. Recruit researchers unfamiliar with the app to measure whether they can complete the tasks without a walkthrough.

## Europe PMC full-text investigation

On December 6, 2026, the public XML request for `PMC6273298` timed out after 21 seconds from the host without response bytes. Inside a Docker gateway, the request timed out at roughly 18 seconds. The same open record was available via the official PubMed Central (PMC) OAI-PMH service. A subsequent real app request to Europe PMC succeeded in about 8.5 seconds, subsequent preview reused its cached response, and the document processor extracted 12 sections with the correct DOI. The observations show intermittent upstream/network delay for this record. They do not identify which network hop was responsible. [Original open-access article](https://pmc.ncbi.nlm.nih.gov/articles/PMC6273298/), [Official PMC API and reuse rules](https://pmc.ncbi.nlm.nih.gov/tools/oai/).

The Python gateway reserves up to 12 seconds of the existing 42-second full-text budget for one PMC archive request after transient primary HTTP/transport failure. It uses at most three primary attempts with bounded exponential backoff, then one fallback. Primary rights denials, missing full text, excessive sizes and final rate-limit responses return directly. A long `Retry-After` also stops automatic fallback. The PMC path validates the record ID, the `pmc-open` set and the embedded article's ID and content. It has a single fallback in flight per gateway with at least 400 ms between start times. Multiple viewers of the same public record share work and cancel it when the last viewer leaves. Successful previews and extraction requests share the existing short-lived, bounded cache. Records preserve the acquisition source and source location.

When an article remains unavailable, the app offers the official archive record. Users can continue with the abstract in search or choose an authorized XML/PDF upload on Scientific Report. The fallback never accesses private subscriptions or works around rights restrictions. The automated suite exercises the forced-failure path, a rights denial, invalid identities, unsafe XML, deadlines and cancellation. In the live probe, the fallback adapter returned the correct standalone JATS from PMC in 0.8 seconds.

## Integrations and privacy

| Integration | Phase 7.6 check |
| --- | --- |
| SerpAPI account and Google Scholar | Existing authorized credential returned HTTP 200 from the account and Scholar endpoints. A single public query returned three titled results. The probe kept the key in process memory. Live Google Search and Patents were outside this check. [Account API](https://serpapi.com/account-api), [Scholar API](https://serpapi.com/google-scholar-api). |
| Zotero and Mendeley | Automated connector contracts passed. The test environment had no usable authorized library credentials, so live account consent, sync, token refresh and attachment access still require a dedicated test account. |
| Gemini and external connectors | Practice projects use local tools. Public provider queries may leave the app when used outside these exercises. Writing, AI answers, external embeddings, and AI-assisted extraction or interpretation require a configured provider. Follow the explicit sharing consent where source content can be sent. |
| Feedback | Local browser storage only. No network submission, screenshots, documents, automatic workspace metadata or behavior tracking from the feedback feature. The tester can review and share a downloaded copy separately. |

The controlled beta is limited by its launch configuration, supplied inputs, and tester agreement. The app cannot reliably decide whether arbitrary uploaded content is confidential. Keep personal, regulated and unpublished data out of this instance. Workspace capability tokens are credentials. Protect the browser profile, backups and local test volumes. Current scoped file and export checks cover unauthorized access and deletion, but are not a substitute for shared-host identity, account recovery, operator access controls and a privacy review.

## Verification and production release blockers

- The complete baseline plus new tests ran successfully. **292 Node tests** passed. **78 gateway and 30 scientific-processor Python unit tests** passed. The isolated pgvector test ran separately on local Supabase and passed. Production build completed with the existing large-bundle warning.
- Chrome completed all three practice projects, reset and reopened an earlier copy, preserved an independent workspace, denied cross-workspace file access and verified local feedback export and removal. The regular project, report, statistics and research-session journeys passed separately. The route sweep checked 34 routes across six viewport widths with reduced motion and ran automated accessibility checks at 320 px and 1920 px.
- Both SQLite and disposable Supabase passed project, evidence, scientific processing, library-independent workflows, statistics, graph, laboratory and advanced-session checks, including jobs, consent, exports, deletion, cancellation and restart. Six SQLite backups passed integrity checks and matched their source snapshots. A separate PostgreSQL restore matched 15 application tables with 205 rows, along with row hashes, RLS policies, indexes and the vector extension. No schema migration is needed for practice copies or feedback.
- The three-service Docker build reached healthy. With the processor stopped, the gateway continued serving saved evidence and returned unavailable scientific readiness. Restarting the processor and gateway restored readiness with the same saved project and molecular result. Both local backend startup paths passed their API checks.
- Standard RDKit jobs now save their calculated InChIKey, which allows the graph to connect a structure to an exactly matching annotated relationship. Previously saved results without an InChIKey keep their original records and the graph keeps their identities separate.
- Docker Scout reported 73 findings each for the FastAPI and processor images, 10 high each. The Express image reported 52 findings, four high. Neither npm advisory scan found a known vulnerability in its tested dependency set. Image counts overlap. The Phase 7.5 [advisory inventory](beta-advisories.csv) records the advisories and package mapping.

| Remaining release requirement | Mitigation or next acceptance check |
| --- | --- |
| Debian base-image findings | Keep services non-root, on loopback/private networks, with managed database files, no privileged mounts and controlled locale settings. Qualify and rescan patched images for the release architecture. Debian lists fixes for some OpenSSL and util-linux findings in newer packages. Trixie's current SQLite is still affected by the representative SQLite finding. Review actual reachability and reconcile the zlib scanner attribution before approving external access. [OpenSSL package status](https://security-tracker.debian.org/tracker/source-package/openssl), [util-linux status](https://security-tracker.debian.org/tracker/CVE-2026-53613), [SQLite status](https://security-tracker.debian.org/tracker/CVE-2026-119373), [glibc status](https://security-tracker.debian.org/tracker/CVE-2026-84243), [scanner attribution](https://security-tracker.debian.org/tracker/CVE-2026-76844). |
| Target hosting, isolation and restore | Require real proxy/TLS, private-service identity, shared quotas, operational alerting, tested restores and retention on the approved host. Avoid sharing bearer tokens across testers. Validate the chosen Linux architecture and available optional scientific dependencies. |
| Live accounts and quotas | Use dedicated Zotero and Mendeley test accounts and consent. Repeat provider checks on the target network. Monitor full-text timeout rate. Distributed instances need coordinated provider rate limiting. |
| Independent researcher and accessibility evaluation | Complete the task checklist and review confusion, incorrect evidence and workflow failures with representative testers. Verify browsers and assistive technologies beyond the local Chrome automation. |

Use the existing [backend rollback procedure](python-backend.md#rollback) if needed. Preserve compatible gateway and worker builds and a consistent database backup. The [Phase 7.5 validation](product-validation-beta.md) documents the broader baseline and prior production checks.

### Repeat the checks

```sh
npm test
npm run build
npm run verify:backend
npm run verify:production
BACKEND_TEST_PYTHON=1 npm run verify:production
backend/.venv/bin/python -m unittest discover -s backend/tests
(cd scientific-service && .venv/bin/python -m unittest discover -s tests)
BACKEND_TEST_PYTHON=1 SCIENTIFIC_VERIFY_RESEARCH=1 SCIENTIFIC_VERIFY_HOSTILE=1 npm run verify:scientific
BACKEND_TEST_PYTHON=1 SCIENTIFIC_VERIFY_RESEARCH=1 SCIENTIFIC_STAGING_DIR=/path/to/disposable-supabase npm run verify:scientific
npm install --prefix .tools/beta --no-save playwright@1.65.2 axe-core@4.14.1
NODE_PATH=.tools/beta/node_modules node scripts/verify-private-beta.cjs 5456
NODE_PATH=.tools/beta/node_modules node scripts/verify-beta-ui.cjs 5456
NODE_PATH=.tools/beta/node_modules node scripts/verify-beta-journeys.cjs 5456
```

Use the loopback beta stack for browser checks. The scientific integration refuses a hosted staging URL. Restore the SQLite backups or local PostgreSQL dump into a separate disposable target to validate them before any environment recovery.
