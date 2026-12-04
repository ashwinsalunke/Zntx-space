# Python-first backend migration matrix

The migration continues from `3b6d483` on `codex/python-backend-migration`. The public entry point is FastAPI. Express and the scientific processor run privately. The React source, workspace capability, database and vault formats, persisted job IDs, and current browser routes use the existing contracts.

This matrix records the cutover. FastAPI and the private Express service are the supported Phase 4 development baseline. [Current architecture audit](python-architecture-stabilization.md)

| Capability | Current owner | Verification and remaining dependency |
| --- | --- | --- |
| HTTP ingress, workspace records, project association | FastAPI | Verified existing SQLite rows, equivalent API responses, cross-workspace denial, project attachment, and reopening across both runtimes. Existing workspace PostgREST and row-level security also passed on isolated Supabase. |
| Scientific jobs | FastAPI | Python owns admission, idempotency, scheduling, progress, revision-checked leases, cancellation, retry, and recovery for documents, molecules, reports, figures, and analysis. SQLite and isolated Supabase passed restart, stale-revision, cancellation, and workspace-scope checks. Express retains intake and execution adapters for documents, figures, and analysis. |
| AI task compilation and citation verification | FastAPI | All 11 public tasks match the Express provider-request and response contracts in the parity fixtures. Python enforces supplied citation identifiers, exact evidence passages, explicit private-source consent, schema checks, correction budgets, and disconnect cancellation. The existing Gemini and OpenAI-compatible transport is reused. Express retains rollback implementations. |
| Scientific Report | FastAPI with private processors | Python admits and assembles reports, rereads scoped sources, checks optional AI measurements and consent, and records usage. Reopening, reviewed figure attachment, source-linked graphs, and export passed. Express retains private downloads, review mutations, and the research-intelligence analysis kernel. |
| Molecular docking | FastAPI lifecycle, Express driver | Python owns the persisted queue, status, cancellation, interruption handling, and results. Express validates PDBQT and limits, stages the inputs, runs the existing pinned AutoDock Vina driver, and serves authorized downloads. The prepared official fixture completed through the Python queue. A controlled driver fixture verified active cancellation. |
| SerpAPI and credential management | FastAPI for SerpAPI | Connection status, account validation, disconnect, and Google Search, Scholar, and Patents requests run in Python. Interoperability tests read Node-written vault entries in Python and Python-written entries in Node. The existing workspace-scoped AES-GCM envelope is shared with retained connectors. Tests used provider fixtures. |
| Other research providers and connectors | Express, with existing Python transport helpers | Paper aggregation, biomedical and regulatory providers, watches, source verification and public PDF routes remain. Europe PMC REST and ranking reuse the Python transport. Zotero and Mendeley OAuth, library sync, MCP, and explicit image generation still use Express. |
| Office exports | Express | The existing DOCX and PPTX builders retain linked references and document, slide, and image layouts. Both archive formats were verified through FastAPI. A Python replacement has yet to demonstrate equivalent rendering, relationships, and download behavior. |
| Phase 3 Figure Intelligence | Existing processor, backend adapters, and React | Real DECIMER inference passed on the local optional installation. The Docker browser verified the Ketcher editor, RDKit structure validation and review state, and a plotted measurement linked to its source. The graph digitization and retrieval fixtures passed. |

## Storage, evidence, and deployment

- The four existing Supabase migrations and all local SQLite databases are still used. Python and Express share the scientific volume and vault. PostgREST retains the existing workspace capabilities, server-only scientific tables, and scoped pgvector RPC. [Storage and setup](python-backend.md#database-and-storage)
- One FastAPI instance owns scientific leases and the docking queue. Node still accesses its original records for retained operations. The public gateway and private processor keep their existing boundaries. [Deployment and rollback](python-backend.md#rollback)
- The hybrid configuration passed local verification. The retained JavaScript services continue to own their current responsibilities. Hosted verification and release remain pending approval.

See the [verification and performance results](python-backend.md#verification) for test counts, benchmark methodology, and limits.
