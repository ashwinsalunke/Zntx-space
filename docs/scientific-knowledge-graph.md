# Scientific Knowledge Graph

Open a completed report and choose **Knowledge Graph → Build knowledge graph**. Search by name, alias or identifier. Open an entity to see identifiers and an available RDKit structure, or select a relationship to inspect each supporting or contradicting record. Filter by entity type, predicate or review status and expand up to three hops. Save a snapshot to retain the current selection and its review state. The graph menu exports JSON and evidence rows as CSV.

Use **Graph-assisted research** to retrieve source-backed paths and related literature. For example, type two formulation names to compare their reviewed excipient records. Select a compound and a relationship filter to trace its reported targets or related compounds. Each step carries its own source. Multi-hop paths are exploratory connections across records. They cannot establish a new experimental or causal finding.

## Inputs, identity and evidence

| Input | Graph coverage |
| --- | --- |
| Existing documents and measurements | Article, document and dataset identities, bibliography links, explicitly identified observations, original units, uncertainty and exact source locations. |
| Completed molecular jobs | Full RDKit InChIKey, structure preview, any matching PubChem CID and ChEMBL identifier from the existing compound lookup. A validated crosswalk may unify exact identifiers. Conflicting crosswalks stay separate. |
| Existing research intelligence and statistics | The latest completed report analysis includes screened literature and linked passages. Up to four recent statistical analyses link estimates to their datasets and contributing rows. |
| Explicitly typed source tables | Drugs, compounds, diseases, phenotypes, genes, proteins, targets, formulations, excipients, papers, trials, methods, measurements, datasets, statistics, outcomes, studies, chemical classes and claims. |
| Optional excerpt interpretation | Opt-in Gemini use within six excerpts of at most 1,000 characters each. Candidate labels and a verbatim supporting passage must occur in the supplied text. Accessible predicates cover reported indications, formulation excipients, reported methods and evaluated outcomes. Proposals remain distinct from established graph retrieval. |

Identifier normalization keeps full InChIKeys, chemically significant distinctions, exact protein accession suffixes, and reported species or other qualifiers. Text aliases help search. Mentions without a valid shared identifier remain source-local. A PDB entry identifies a structure record that can contain several entities. It does not establish the identity of a protein chain by itself.

Typed source tables use the headers `subject_type`, `subject`, `relation`, `object_type`, and `object`. Optional headers are `subject_id`, `object_id`, `subject_aliases`, `object_aliases`, `subject_qualifier`, `object_qualifier`, `polarity`, `category`, `condition`, `organism`, `assay`, `value`, `unit`, `uncertainty`, `evidence`, and `source_url`. Use `|` between aliases. Use `supports` or `contradicts` for polarity and `observed`, `calculated`, `predicted`, `proposed` or `externally-curated` for provenance. A table may omit a relation on an entity-only row. IDs use namespace prefixes such as `uniprot:P00520`, `nct:NCT00000000` (format illustration), `pubchem:2519`, or `record:preparation-a` for an explicit ID scoped to the source document. Use a stable qualifier when the records distinguish species, salts, mixtures or forms.

Relationship types include reported targets, reported indications, chemical classes, excipients, reported measurements and methods, trial interventions, evaluated outcomes, statistical datasets, reported activity, claim evidence, citations and encoded proteins. Each predicate accepts defined types on each side. Source-table claims require review. A review records the decision and a reason. Correct a source table by supplying its corrected version and rebuilding the graph. Review notes and snapshots preserve the earlier record.

Research retrieval uses bounded keyword and local-concept ranking over linked sources. It can reuse an existing consented public semantic ranking for the same query. It does not send graph data to an external embedding service. Conflicting evidence remains visible for comparison and is withheld from established paths. Potential gaps describe coverage inside the selected graph, such as an unreviewed relationship or a single supporting record. A literature search can reveal additional evidence.

## Workspace memory and export

Sharing is off by default. A snapshot can opt specific reviewed, unopposed relationships into reuse within the same private workspace. A later research query must opt into memory and can retrieve that record only while the source project remains accessible. The destination project retains a reference and the original provenance. Removing the snapshot or graph revokes reuse. Returning a shared relationship to review also removes it from memory retrieval.

Exports retain identifiers, source and file digests, source locations, polarity, extraction method, original conditions, verification and applicable license links. Quoted passages and claim wording are included in exports only for recognized CC BY or CC0 source declarations. Other source records export their metadata and original links. Within the workspace, the evidence panel can display authorized source passages. Snapshot exports use the saved decision state.

## External provider evaluation

The graph reuses recorded PubChem and ChEMBL lookups and local RDKit results. The five additional providers were evaluated for exact lookup and attribution, and are link-only in this phase. Building, searching and exporting a deterministic graph makes no new provider requests.

| Provider | Verified contract and deployment consideration |
| --- | --- |
| ChEBI | Public REST and downloadable ontology. Preserve ChEBI accession and data version. Its data are CC BY 4.0. Numeric quotas for the proposed lookup path need confirmation before a live adapter is released. [REST API](https://www.ebi.ac.uk/chebi/tools) · [License and citation](https://www.ebi.ac.uk/chebi/about) |
| MeSH | Descriptor JSON, vocabulary downloads and SPARQL. Keep descriptor and supplementary record identifiers distinct, with NLM attribution and applicable distribution terms. An adapter should use exact-ID reads or a dated distribution with its own request budget. [MeSH RDF](https://id.nlm.nih.gov/mesh/) · [NLM terms](https://www.nlm.nih.gov/databases/download/terms_and_conditions_mesh.html) |
| UniProt | Exact accession REST and cursor-based query pagination, with a documented maximum page size of 500. Preserve isoform and taxonomy. Credit UniProt under CC BY 4.0 for copyrightable database content. An exact-ID adapter would use a small bounded budget and handle throttling. [API manual](https://github.com/ebi-uniprot/uniprot-manual/blob/main/help/api_queries.md) · [License](https://www.uniprot.org/help/license) |
| Open Targets | GraphQL for targeted retrieval and release downloads for larger workloads. Record the release and source-specific licensing and attribution before enabling any importer. Target–disease associations carry their own evidence categories. [Data access](https://platform-docs.opentargets.org/data-access) · [Licenses](https://platform-docs.opentargets.org/licence) |
| RCSB PDB | REST/GraphQL for entries and entity records. Retain the entry plus the chain or polymer entity and source species. The PDB archive uses CC0. RCSB recommends starting at a few requests per second and handling HTTP 429 with backoff. [API and limits](https://www1.rcsb.org/docs/programmatic-access/web-apis-overview) · [wwPDB usage](https://www.wwpdb.org/about/usage-policies) |

## Startup and storage

Use the existing FastAPI, Express and private scientific processor startup. With the dependencies installed, run:

```sh
SCRAPETX_RUN_SCIENCE=1 npm run dev
```

Open a completed report on [the local workspace](http://127.0.0.1:5173/scientific-report). Compose starts the same three services and publishes only FastAPI. The graph adds no required credentials or services. Optional Gemini extraction uses the existing server provider settings and consent flow. [Backend and Docker setup](python-backend.md)

- SQLite stores graph tables in the existing private scientific database, `SCIENTIFIC_DATA_DIR/jobs.sqlite`. Keep a consistent database backup with the source files.
- Supabase adds six data tables and a versions table, scoped foreign keys, indexes, and restricted invoker RPCs. Apply the graph migration after the existing Statistics migration on approved environments. Retain the server-only Supabase credentials and pgvector. The local verification used a separate, disposable stack. [Graph migration](../supabase/migrations/20261205031037_scientific_knowledge_graph.sql)
- The job writes the normalized graph and completes its job lease in one database transaction. Repeat builds reuse the current input fingerprint. There are 480 nodes, 500 edges, 640 evidence items, and 960 names per version. Search returns up to 24 matches per page and an exploration shows up to 44 nodes and 60 edges. Per-root expansion reads up to ten neighboring edges. Retained graph data is cached per workspace and version for up to 45 seconds. Version removal and review updates invalidate that cache on the gateway.
- Existing phase features retain their rollout and rollback paths. During an Express-first rollback, graph jobs remain Python-owned. Keep the graph schema so the FastAPI version can resume use.

## Public API

Use `X-Workspace-Token` and the report's `X-Research-Project` context. Base path `/api/scientific/knowledge-graph/{reportId}`. Job progress, cancellation and retry use the existing scientific job endpoints.

| Route relative to base | Contract |
| --- | --- |
| `GET /` | Available versions and active or failed builds |
| `POST /versions` | Build from current report inputs. Optional `{aiMode:"text",shareWithAi:true}` permits excerpt interpretation. Returns a job ID |
| `GET /versions/{id}` | Query `q`, `kind`, `predicate`, `review`, `root`, `depth` and `page`. Returns paged matches plus the bounded graph |
| `GET /versions/{id}/entities/{entity}` · `GET /versions/{id}/edges/{edge}` | Entity identity and source details, or edge provenance and review history |
| `POST /versions/{id}/edges/{edge}/reviews` | Append `{revision,decision,note}`. A stale revision returns HTTP 409 |
| `GET/POST /versions/{id}/snapshots` · `GET/DELETE /versions/{id}/snapshots/{snapshot}` | Save or read a named graph selection and revoke reuse. A write accepts the explorer filters, `label` and `shared` |
| `POST /versions/{id}/research` | Retrieve paths, literature, scope-limited gaps and eligible formulation comparisons. Accepts `q`, `root`, `kind`, `predicate`, `depth` and optional `includeMemory` |
| `GET /versions/{id}/export?format=json\|csv` | Export the graph or pass `snapshot` to export a saved selection |
| `DELETE /versions/{id}` | Remove graph content and all attached snapshots and reviews |

## Validation and release requirements

The [annotated fixture set](../fixtures/scientific/knowledge-graph/README.md) separates synthetic relationships from two manually transcribed public database records. Report these results separately. The public set measures structured ingestion and evidence linkage on a small specimen. Unstructured extraction needs broader expert review and live provider validation.

| Check against annotations | Synthetic table | Public records |
| --- | ---: | ---: |
| Entities, precision and recall | 24/24, both 100% | 5/5, both 100% |
| Typed relationships, precision and recall | 16/16, both 100% | 2/2, both 100% |
| Evidence location and polarity | 17/17 | 2/2 |
| Exact identity and alias checks | 4/4 | 3/3 |
| Duplicate and ambiguity checks | 4/4 | 2/2 |
| Unsupported rows rejected | 2/2 | — |

Local timings on Apple M4. Python timings use 420 synthetic nodes and 479 edges. HTTP timings use 32 requests at eight-way concurrency against the report fixture and include FastAPI and storage. All benchmark operations use fixture data and zero external provider requests.

| Workload | Median | p95 |
| --- | ---: | ---: |
| Build and index synthetic graph | 5.36 ms | 12.54 ms |
| Warm identifier and alias lookup | 1.20 ms | 1.23 ms |
| Warm three-hop traversal, eight workers | 0.017 ms | 0.024 ms |
| Warm concurrent HTTP, SQLite | 7.43 ms | 9.26 ms |
| Warm concurrent HTTP, isolated Supabase/PostgREST | 19.26 ms | 26.32 ms |

All 286 Node tests and 73 Python unit tests passed. The isolated pgvector integration passed separately. The production build, both production startup modes, the compatibility harness, the three-service Docker startup and the SQLite and isolated Supabase integrations passed. The local Supabase security and performance advisors reported no warnings. In the browser, alias search opened supporting and contradicting rows, a review and snapshot reopened after reload, an ethanol graph entity displayed its RDKit structure, and graph scrolling remained inside its container at a 375-pixel viewport.

```sh
npm test
backend/.venv/bin/python -m unittest discover -s backend/tests -v
(cd scientific-service && .venv/bin/python -m unittest discover -s tests -v)
backend/.venv/bin/python -m backend.benchmark_knowledge_graph
npm run build
npm run verify:backend
BACKEND_TEST_PYTHON=1 npm run verify:production
BACKEND_TEST_PYTHON=1 SCIENTIFIC_VERIFY_STATISTICS=1 SCIENTIFIC_VERIFY_GRAPH=1 SCIENTIFIC_BENCH_GRAPH=1 npm run verify:scientific
```

Set `SCIENTIFIC_STAGING_DIR` to the work directory of a disposable Supabase CLI stack to repeat the integration on local PostgREST. Copy the repository migrations into that directory and use separate loopback ports. The harness tests browser-role denial, project and workspace isolation, evidence locations, reviewed snapshots, deterministic reopens, and pgvector through that local stack.

Live Gemini extraction, wider independent validation, and a hosted migration remain release checks. Reassess the previously reported Docker base-image findings separately. Training proprietary models, fully automated drug discovery, laboratory management and commercial subscriptions are outside this phase. [Architecture release findings](python-architecture-stabilization.md#dependency-audit)
