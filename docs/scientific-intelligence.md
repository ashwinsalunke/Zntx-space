# Scientific research intelligence

Open a completed Scientific Report and select **Research intelligence**. Enter a research question, add optional population, outcome and screening criteria, then preview the search strategy. Run the strategy to create a saved analysis in the report's project. Select a past run to continue screening or reviewing evidence. The original report and its document jobs remain independently available.

## Retrieval and screening

- **Public search** sends the question and supplied population and outcome to Crossref and Europe PMC. Clear the public-search option to work exclusively with the report's supplied sources. Search history shows the queries, returned coverage and individual provider failures.
- **Local ranking** combines BM25 and deterministic scientific term vectors. Query expansion uses a small controlled synonym list. Results show each rank separately. Each run screens up to 32 candidates including the attached report sources.
- **Optional semantic ranking** uses Google's native embeddings for the submitted query and public titles and abstracts after permission is recorded on the run. Source excerpts from uploads stay local for ranking. A failed embedding request falls back to the keyword and concept ranks.
- **Evidence assessment** records which excerpts support the candidate study design and which reporting markers were found. A marker is a direct passage match. The reviewer still decides what it says about study quality. Screening uses year, candidate design and retrieved abstract coverage. The run preserves automated decisions and timestamps manual decisions and reasons.
- **Verification** opens the indexed title or abstract, or the original file and location when supplied. Confirm or reject a claim or reading from the evidence dialog. Decisions in an analysis apply to that snapshot. Exports include provenance, screening history, original and normalized readings, and verification status.

## Measurements and proposed research

Conversions use an allowlist of same-dimension units. Original values, signs, limits, uncertainty, units, extraction methods and source locators remain present. Every observation retains its data kind. Unknown units or values stay unavailable for normalization.

Comparison flags require different source records, the same candidate design, the same outcome and explicit matched study conditions, measured source-matched scalars, and confidence intervals at the same reported level. A flag identifies non-overlapping intervals for review. An excluded or rejected input supersedes the flag. The analysis does not statistically pool results or infer effects from metadata.

Gaps apply to the materials assessed in the current run. Hypotheses and roadmaps propose literature review and secondary-data evaluation. They identify sources that motivated the proposal and criteria for later evaluation.

## Configuration and deployment

Follow the [scientific service startup instructions](scientific-processing.md). The existing FastAPI processor, Express application and private workspace capability remain in use. Local development adds an SQLite vector cache and upgrades existing scientific job storage on startup. Node.js 22.13 or newer is required.

For a Supabase installation, apply these migrations in order to the intended database before starting the updated Express service:

1. The workspace records migration already used by the application.
2. [Scientific processing jobs](../supabase/migrations/20261203074735_scientific_processing_jobs.sql).
3. [Scientific research intelligence](../supabase/migrations/20261203132627_scientific_research_intelligence.sql), which uses pgvector in the `extensions` schema.

Check the extension schema in staging if the database already uses pgvector. The new table and cosine similarity RPC use the backend's private `SCIENTIFIC_SUPABASE_SECRET_KEY`. Cache entries are partitioned by workspace and project, with a 30-day lifetime and up to 256 entries per scope. PostgreSQL ranks the bounded candidate set exactly. The existing `SCIENTIFIC_DATA_DIR` still needs a persistent volume for originals and local ranking data. [Supabase pgvector](https://supabase.com/docs/guides/database/extensions/pgvector)

| Optional server setting | Use |
| --- | --- |
| `SCIENTIFIC_EMBEDDING_MODEL` | Override the native text embedding model with one that supports batch retrieval embeddings at 768 dimensions. |
| `SCIENTIFIC_EMBEDDING_USD_PER_MTOK` | Price in USD per million embedding input tokens for a displayed cost estimate. |
| `SCIENTIFIC_AI_INPUT_USD_PER_MTOK` | Price in USD per million input tokens for scientific extraction. |
| `SCIENTIFIC_AI_OUTPUT_USD_PER_MTOK` | Price in USD per million output tokens for scientific extraction. |

The job ledger captures provider token counters when supplied and labels fallback input estimates separately. The configured flat rates approximate processing costs. The provider's billing dashboard is authoritative for charges, discounts and other pricing adjustments. A result interrupted before a usage response may have unrecorded spend. [Gemini embeddings and task types](https://ai.google.dev/gemini-api/docs/embeddings)

## Verify

```sh
npm ci
(cd scientific-service && .venv/bin/python -m unittest discover -s tests -v)
(cd scientific-service && .venv/bin/python benchmark.py)
node scripts/benchmark-intelligence.mjs
npm test
npm run build
npm run verify:production
npm run verify:scientific
```

For PostgreSQL integration, apply all three migrations to a disposable loopback Supabase stack and set `SCIENTIFIC_STAGING_DIR` to its CLI work directory before running `npm run verify:scientific`. The test verifies save and reopen, access denial, provider-shaped storage and actual pgvector cache and cosine queries through PostgREST. It uses synthetic documents and local credentials.

The December 3 synthetic benchmarks covered 16 expected measurement values and locators, four missing values, six study-design labels, and 13 exact claim passages. All matched their fixture ground truth. Ranking found all three hand-labeled relevant studies in the first three results. The fixture runs had zero provider cost. A separate live Gemini request returned two 768-dimensional vectors for synthetic text. The endpoint supplied no token counters or billed costs for that request.

The benchmarks measure small fixture sets. Broad accuracy on real-world publications, risk-of-bias evaluation, and provider availability vary by source and require separate validation. The local Supabase stack is the staging target for these checks. Hosted migration and deployment are separate release actions. Advanced optical chemical recognition, automated meta-analysis and knowledge graphs are deferred.
