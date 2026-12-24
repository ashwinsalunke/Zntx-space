# Hostinger beta release verification

This preparation starts at `90e46de` and preserves all 49 development commits since the previous remote main `3e16b6cdf98ade0e76fd6b050243901dbdfea492`. Main is an ancestor of the verified development history. The backup branch `codex/main-backup-pre-hostinger-20261206` and annotated tag `rollback/pre-hostinger-20261206` preserve that original main on GitHub. They provide a source rollback reference. The authenticated production recovery procedure uses a compatible beta release and paired database/files snapshot.

## Repository and automation audit

Reviewed the tracked repository inventory, development history, manifests, Docker build contexts, storage boundaries, migration files, scientific fixtures and deployment entry points. The tracked tree contains no local environment secrets, private databases, uploaded document directories, node_modules or build output. Scientific assets are the documented public/licensed or synthetic fixtures. The unrelated untracked `hostinger-site/` and `wordpress-migration/` directories are excluded from this release and Docker contexts.

Gitleaks scanned 87 commits reachable in the repository and approximately 4.95 MB of changes. Its two findings are the explicit fake keys in `tests/connections.test.js` and `tests/library-sync.test.js`, used only with mocked requests. Both were inspected. No real credential was identified. Secret scanning cannot prove the absence of every unknown credential format. Local tools, caches, snapshots and runtime configuration remain Git-ignored.

GitHub API checks found zero Actions workflows, repository webhooks and deployment records. The GitHub Pages API returned 404. Existing Vercel projects reported through GitHub commit statuses. The `scientific-service` deployment failed for `c8dd329`. The separate `backend` project reported a completed deployment for `f6ce313`. The repository root, `backend` and `scientific-service` each have a configuration that disables automatic Vercel deployments from `main`. The prepared VPS uses manual reviewed-commit deployment. [Vercel Git deployment configuration](https://vercel.com/docs/project-configuration/git-configuration)

## Phase inventory

| Capability | Retained implementation and verification |
| --- | --- |
| Phase 1 structured processing and provenance | FastAPI jobs, scientific worker, JATS/PDF extraction, RDKit and measurement evidence; SQLite and Supabase integration |
| Phase 2 scientific intelligence | Query/ranking, retrieval, pgvector and evidence review; isolated cosine/cache tests |
| Phase 3 vision | DECIMER adapter, Ketcher editor, RDKit, figure intelligence and graph digitizer; existing unit and integration regression coverage |
| Phase 4 scientific statistics | Deterministic analysis, original units, pharmaceutical calculations and reproducible exports; scientific fixtures |
| Phase 5 knowledge graph | Scoped entities, reviewed relationships, evidence and versioned graph exports; graph integration |
| Phase 6 laboratory workspace | Versioned laboratory records, independent review and append-only audit history; lab integration |
| Phase 7 agentic research | Reviewed plans, persistent execution, traceable calculations and reports; research-session integration |
| Phase 7.5 product audit | Existing accuracy and privacy fixtures and evaluation documentation |
| Phase 7.6 controlled beta | Three practice projects, onboarding and voluntary local feedback; browser workflows |
| Phase 7.7 invitation beta | Verified accounts, private files, workspace separation, administrator bounds and usage quotas; unit and browser checks |
| Phase 7.8 hardening | Resource admission, recovery tooling, pinned multi-stage images and TLS/host policy checks |

## Caddy resolution

Caddy 2.11.9 still pulled go-jose v3 through smallstep certificate tooling despite patching its v4 dependency. The build now pins smallstep certificates to `v0.30.3-0.20261105213751-6d5a251fbe01`, cli-utils to `v0.13.0`, and go-jose v4 to `v4.1.9`. This follows the upstream Caddy dependency change. The compiled binary's module inventory contains v4.1.9 and no go-jose v3. [Upstream change](https://github.com/caddyserver/caddy/commit/31f9f0cb99491fdd1a27f82793b78d216c5b2a76)

The rebuilt Linux ARM64 edge passes trusted ACME issuance and automatic renewal with Pebble, including hostname/chain validation and a changed certificate serial. The actual beta Compose stack was tested over HTTPS using local Supabase and Mailpit. Public DNS, real SMTP and target-host renewal remain deployment acceptance checks.

Docker Scout reports two remaining edge findings and zero high/critical findings. The historical Phase 7.8 advisory inventory remains available with its original scan context. The current edge residuals follow.

| Advisory | Package/version | Mitigation and remaining risk |
| --- | --- | --- |
| GO-2026-5932, unclassified | golang.org/x/crypto 0.58.0 | Unmaintained OpenPGP implementation is compiled into the dependency tree. ScrapeTx has no OpenPGP route. Preserve restricted certificate inputs and private admin boundaries; review upstream replacement before adding OpenPGP functionality. |
| CVE-2026-128085, medium | go.opentelemetry.io/otel/sdk/log 0.22.0 | The deployed Caddy configuration has no OpenTelemetry log exporter. Keep external tracing/log exporters disabled until the dependency is patched and qualified. |

The scientific service and application image scans and final test outcomes are recorded below. Repeat all image scans on the Hostinger target architecture before exposure. This preparation does not grant blanket security clearance.

## Verification and outstanding launch checks

The full regression run passed 294 Node tests and 121 Python unit tests (91 gateway and 30 processor). The single environment-dependent Python pgvector test was skipped in the ordinary unit run; actual pgvector behavior was exercised by the isolated integration suite. Vite production build, FastAPI/Express parity, both production startup suites, SQLite scientific workflows, isolated Supabase/pgvector and read-only beta database policy validation passed. The existing large frontend chunk warning remains. npm production dependency audit reported zero vulnerabilities.

The edge scan contains zero high/critical findings, one medium and one unclassified finding. FastAPI and scientific worker scans each contain zero high/critical findings, one medium and 27 low Debian package advisories. Those shared Debian advisories and mitigations are retained in the historical inventory. Express also has one medium and 27 low findings, with zero high/critical findings. No vulnerabilities were suppressed. The local PostgreSQL rehearsal uses a disposable database with synthetic workspace data. The first attempted database fixture was unavailable because macOS occupied its local port; a separate disposable stack was used. The beta database correctly denied the ordinary pre-beta browser workspace API, so the standard scientific suite ran against its isolated base-migration fixture, while beta permissions were exercised through the authenticated HTTPS deployment.

The full HTTPS browser run passed all three practice projects, verified email activation, single-use and expired codes, returning login, workspace and administrator separation, private originals and archive exports, concurrent upload limits, request-size limits, foreign-origin denial, account disabling, mobile logout and queued account erasure. The disposable Auth fixture was explicitly set to a 60-second code lifetime for the expiry test.

The rollout requires owner approval of the target VPS, hosted migrations, real email testing, DNS and public exposure. Confirm Ubuntu updates, operator recovery access, Hostinger firewall, Docker forwarding rules, volume encryption and backups, x86_64 native runtime and image scans, load margins and provider billing before inviting researchers. Local testing uses public or synthetic scientific data and demonstrates software behavior; researcher validation remains a later beta activity.

Use the [Ubuntu 24.04 deployment and update runbook](hostinger-vps.md) for exact setup, persistent storage, release image tags, database instructions, DNS, invitation configuration, rollback and recovery. Keep the same Compose project and external configuration paths through every update.
