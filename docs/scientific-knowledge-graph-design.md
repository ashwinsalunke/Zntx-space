# Scientific Knowledge Graph design

## Existing records

FastAPI owns report assembly, job leases, project scope, and the statistics API. The processor supplies structured JATS/CSV tables with file digests and row locations, measurement qualifiers and uncertainty, and RDKit structures with full InChIKeys. Molecular jobs retain exact PubChem and ChEMBL source records when available. Report analyses already rank literature using a Python hybrid retrieval engine with PostgreSQL pgvector or local storage. Their study and claim records carry source excerpts and references. Use these records as graph inputs.

The existing job store already supports retries, cancellation, deduplication, and progress. Add a Python-owned graph child job. Keep Express's existing document and search services and preserve the current report and Statistics contracts. Graph retrieval ranks local evidence against the question using the existing Python ranker. Related paths remain navigation aids.

## Data and boundaries

| Record | Purpose |
| --- | --- |
| Version | Version ID from the scientific job, workspace, source report/project, input fingerprint, extractor version and build diagnostics. Source revisions participate in the fingerprint. |
| Entity | Typed stable identity and display fields. Use exact source identifiers or a source-local identity for mentions without one. |
| Name | Aliases and typed exact identifiers attached to their entity and version. Search may use aliases. Identity uses exact identifiers and recorded distinctions. |
| Relationship | Subject, controlled verb, object and context. Keep organism, assay, value, unit and original uncertainty when supplied. Direction records what the source reports. |
| Evidence | Original document and row or section, database record, or statistical run and dataset. Each record has a polarity, extraction method and provenance category. Contradictory evidence may coexist with supporting evidence. |
| Review | Explicit recorded decision and reason for an edge, with an append-only revision. Review never rewrites the source. |
| Snapshot | Immutable selection of nodes and edges and a review cutoff. The owner can opt a reviewed selection into same-workspace reuse and revoke it by removing the snapshot. |

Scope every record to its authenticated workspace and parent report. Use the same scientific database directory in SQLite. In Supabase use normalized, explicitly granted server-only relations with forced RLS, workspace-qualified foreign keys, and transactional publishing checked against the active job attempt. Cache immutable graph inputs only. Check report eligibility on reads, and invalidate cached content on removal. Limit query depth, branching, versions, evidence, and retained snapshots. Postgres and SQLite remain the supported stores.

The deterministic path reads report document metadata, table rows, references, source-matched measurements, saved statistics and molecular results. Explicitly typed source tables support labels for compounds, indications, diseases, phenotypes, genes, isoforms, proteins, targets, excipients, formulations, trials, studies, methods, outcomes, measurements, statistical results, and claims. A controlled set of typed verbs prevents incompatible endpoint pairs. Use the complete InChIKey. Preserve records with different salts, stereochemical layers, isoforms, species, or product identities. Identical display names alone confer no equivalence. Unstructured language can use optional Gemini candidate extraction after explicit sharing consent. Accept candidates only from supplied exact passages, retain their location, and require review. Provider failure preserves the deterministic graph with a warning. Paths and proposed links stay out of established-evidence and memory traversal until eligible.

## API contracts

All routes are under `/api/scientific/knowledge-graph/{reportId}` with the existing workspace token and project access. IDs are opaque. Lists and responses are bounded.

| Endpoint suffix | Contract |
| --- | --- |
| `GET /` · `POST /versions` | List versions and build jobs. Start a job from current evidence, with optional excerpt-sharing consent. Use existing job status, cancel and retry routes. |
| `GET /versions/{id}` | Query, paginate and filter nodes. A root and bounded depth expand related entities. Return direct evidence-backed edges and explicitly labeled paths. |
| `GET /versions/{id}/entities/{entityId}` | Entity, exact IDs, aliases, source details and optional existing structure file reference. |
| `GET /versions/{id}/edges/{edgeId}` · `POST /versions/{id}/edges/{edgeId}/reviews` | Evidence for both polarities. Append a verification decision or a correction note against the latest revision. |
| `GET/POST /versions/{id}/snapshots` · `GET/DELETE /versions/{id}/snapshots/{snapshotId}` | Inspect and version a filtered selection. Making a snapshot available to other projects requires explicit opt-in. |
| `GET /versions/{id}/export?format=json\|csv` | Evidence-linked graph export. Include source licenses and omit externally restricted passages from redistribution. |
| `POST /versions/{id}/research` | Return graph evidence paths, hybrid-ranked literature and limited-coverage research gaps. Same-workspace memory is opt-in and requires read access to the source project. |
| `DELETE /versions/{id}` | Remove graph data and snapshots. Source documents and other jobs keep their own lifecycle. |

## Acceptance criteria

1. Build, cancel, retry, deduplicate and reopen a graph from a completed report. A different workspace, missing project, or stale lease cannot publish or read graph content.
2. Annotated synthetic fixtures cover positive and conflicting evidence and all supported entity and relationship categories. Same-name, stereo, salt, isoform and species examples stay distinct. Missing endpoints, mismatched types, invalid IDs and unsupported passages are rejected or marked provisional as appropriate.
3. Read provenance from a version, review or snapshot. Compare two snapshots and reopen from the original report. Removing a version revokes its snapshots and memory reuse.
4. Test private-source consent, provider failure, invalid candidates, bounded expansion and concurrent reads, and confirm that unreviewed or rejected claims do not become established facts.
5. Evaluate licensed public records separately from synthetic fixtures. Report extraction precision/recall, resolution and duplicate accuracy, typed matching, location coverage, negative controls, and graph latency against the tested fixture sizes.
6. Run the baseline Node and Python suites, Vite build, Docker startup, local SQLite and isolated PostgREST/pgvector integration, and desktop and narrow browser checks. Review dependency and release findings separately.
