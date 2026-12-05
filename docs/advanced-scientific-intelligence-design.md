# Scientific research session design

Phase 7 starts at `547849f`. Agent Gallery assembles prompts and opens existing tools. Research Workflow manages drafting and slides. Scientific Report owns extraction, chemistry and figures. Its linked workspaces own screening, statistics and graph research. The laboratory owns versioned observations and independent review. Phase 7 coordinates those tools inside Scientific Report.

| Existing subsystem | Session use |
| --- | --- |
| Scientific Report and research intelligence | Completed extractions, source locations, prior screening decisions, and comparability checks |
| FastAPI ranking and discovery | Existing query planner, Europe PMC transport, BM25, local concepts, and optional public embeddings |
| Statistics and chemistry | Validated saved calculations and RDKit artifacts. A selected local descriptive calculation reuses the statistics engine. |
| Knowledge Graph and Laboratory | Reviewed snapshots and lab observations. Workspace, project and lab actor scope apply. |
| AI adapter and Office | Constrained selections from public evidence IDs and the authenticated DOCX renderer |

## Flow and containment

The compiler makes a bounded DAG from validated source references and explicit options. It pins selected artifacts and hashes the plan, project, actor scope, and provider configuration. The run endpoint checks the digest and receives explicit approval for external calls. The worker checkpoints validated steps and resumes the same plan after cancellation or restart. A persisted external-call reservation prevents a repeated charge when a response is interrupted.

The existing Python lease runner uses a separate server-only research job table or SQLite file. Phase 6 and ordinary scientific endpoints have no route to these records. Lab-backed runs are bound to the active issuing actor. External inputs are limited to separately approved public queries and bounded public metadata. Documents and model output are data. Quotas, a 120-second deadline, three attempts and bounded retention apply.

## API contracts

| Route under `/api/research-sessions/{project}` | Purpose |
| --- | --- |
| `GET /context` and `GET /context/{report}` | Authorized input choices and model capabilities |
| `POST /plan` | Validate input, resolve pins and return the DAG, sharing scope and limits |
| `GET /` and `POST /` | Read scoped history or queue the reviewed plan |
| `GET /{id}` | Progress, checkpoint statuses and evidence-backed output |
| `POST /{id}/cancel` and `POST /{id}/resume` | Pause or resume within plan and attempt limits |
| `POST /{id}/review` | Apply a human review note against the current result revision |
| `GET /{id}/export/{format}` and `DELETE /{id}` | Export authorized output or remove a stopped session |

All requests require the workspace token and explicit project. Lab inputs require the existing lab header. New PostgreSQL rows use RLS and server-role grants. SQLite uses the same optimistic revision and lease protocol. [Supabase Data API controls](https://supabase.com/docs/guides/api/securing-your-api)

## Acceptance

1. Run a local report through plan approval, evidence retrieval, critique, resume and reopen. Reject malformed plans, stale pins and scoped access violations.
2. Use existing artifact and calculation interfaces. Verify outside calls and failed responses are bounded and disclosed.
3. Add the session controls and evidence inspector to Scientific Report. Exercise both databases, Docker, existing tests, and desktop and mobile browsers.
4. Add versioned offline evaluation and approved annotation manifests. Measure synthetic and public-reference cases separately. Independent scientific review and model training have separate release criteria.
