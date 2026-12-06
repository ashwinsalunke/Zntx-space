# ScrapeTx private beta runbook

Phase 7.7 prepares a single-host, invitation-only environment for a small group of researchers. Use public or synthetic sources and data. ScrapeTx is research-use software and its scientific outputs require researcher review. Keep personal, regulated and unpublished material out of this beta. The [release checklist below](#remote-beta-release-checklist) applies before exposing the listener to participants.

## Deployment architecture

```mermaid
flowchart LR
    Browser[Researcher browser] -->|HTTPS| Edge[Caddy]
    Edge -->|Private edge network| API[FastAPI and React assets]
    API -->|Authenticated private network| Legacy[Express compatibility and AutoDock Vina]
    API -->|Authenticated private network| Worker[Python scientific processor]
    API -->|Scoped Auth and data calls| Postgres[Dedicated Supabase PostgreSQL and pgvector]
    Legacy -->|Scoped server data calls| Postgres
    API --> Disk[Private workspace volume]
    Legacy --> Disk
```

- **Caddy** is the only published listener. It terminates TLS, limits request bodies to 12 MiB, rejects public access to service-only routes and forwards client addresses to FastAPI. Images run as nonroot with read-only root filesystems, dropped capabilities, bounded logs and explicit CPU and memory limits.
- **FastAPI** owns authentication, authorization, the usage ledger, protected API entry, scientific job scheduling and storage scope selection. Browser-supplied workspace credentials are removed. Each account has its own derived scope. Practice projects get separate scopes under the same account's quota.
- **Express and the Python processor** have no host-published ports. Internal calls carry server-only credentials. The compatibility image installs the repository's checksum-pinned AutoDock Vina 1.2.7. Run one gateway and one compatibility instance against the private volume. The gateway holds a volume lock and owns queue recovery; concurrent replicas sharing the same volume are outside this design.
- **PostgreSQL and pgvector** hold workspace records and scientific job results. **The private workspace volume** holds the beta control database, uploaded document bundles, docking artifacts and device-independent local stores. Its regular SQLite mode remains available for loopback-only development. Originals are read through permission-checked APIs. Encrypt the volume and backups and restrict operator access to the host and Supabase organization.
- **Health** is exposed as small responses at `/healthz` for gateway liveness and `/readyz` for verified database configuration, available processor and compatibility service, and sufficient free disk. Administrators see individual component health in the app. Compose restarts exited processes. A supervisor should alert on persistent readiness failure so an operator can investigate, rather than continually interrupting running jobs.

## Host sizing and monthly cost

The disposable ARM64 Linux containers running under Docker Desktop used approximately 34 MiB for Caddy, 53 MiB for FastAPI, 93 MiB for Express and 259 MiB for the Python processor at their sampled maxima in six snapshots. Combined maxima were about 440 MiB, with the processor reaching 86% of one CPU in one sample. This excluded PostgreSQL, the browser, host overhead, concurrent docking, and production-scale data. The 24 authenticated HTTPS record reads with four in flight had a 26.4 ms p95 against local Supabase. These are small-workload measurements.

| Item | Planning assumption | Indicative monthly USD |
| --- | --- | ---: |
| Private Linux host for a small, staggered cohort | 2 vCPU, 4 GB RAM and about 40 GB SSD. The Hetzner EU CX23 illustrates this size where it is available. | $6.49 |
| Host with headroom for concurrent parsing and Vina | 4 vCPU, 8 GB RAM and about 80 GB SSD. The EU CX33 x86 example is $9.99, and CAX21 ARM64 is $12.49. | $9.99–$12.49 |
| Managed database | A dedicated Supabase Pro project is the budget baseline. It includes daily database backups. | From $25 |
| Gemini | 1,000 standard price generation requests averaging 5,000 input and 500 output tokens at $0.25 and $1.50 per million. | About $2 |

Budget **about $31–38/month for compute and database**, plus Gemini, email delivery, IPv4, domain and encrypted off-host backup storage. The example excludes VAT and network or storage overages. Choose a supported region based on the researchers and host requirements. Use the 4 vCPU and 8 GB option for the first multi-user round if docking and PDFs will overlap. Keep an eye on CPU throttling, disk growth, memory and failed jobs before increasing quotas. The sample fixture backup sizes were 576 KiB for PostgreSQL and 8 KiB for the app volume. Size disk capacity from incoming PDFs, reports, image artifacts, database growth, images and backup retention on the actual pilot. [Hetzner specifications](https://www.hetzner.com/cloud/cost-optimized/), [Hetzner regional prices](https://docs.hetzner.com/general/infrastructure-and-availability/price-adjustment/), [Supabase pricing](https://supabase.com/pricing), [Gemini standard rates](https://aistudio.google.com/docs/pricing#gemini-3.1-flash-lite)

## Configure a dedicated environment

1. Build on a supported, patched Linux host with Docker Engine and the Compose plugin. Restrict SSH and the hosting console to named operators with MFA. Limit ingress to the required web ports at the provider firewall. Docker's published ports need their own verification at the network boundary. Keep CI and host secrets separate and out of Git and Docker image layers. [Docker firewall behavior](https://docs.docker.com/engine/network/packet-filtering-firewalls/)
2. Use a **new, dedicated** Supabase staging or private-beta project after approval. Review and apply the checked-in [base migrations](../supabase/migrations/) in order using the connected project or an explicit database target. Apply [the beta server-role overlay](../deployment/beta/20261206120520_beta_workspace_server_role.sql) only to that dedicated database after the base migrations. It revokes direct browser access to `zntx_records`. Confirm the expected grants and pgvector in the SQL console. This phase rehearsed the overlay on a disposable local Supabase database.

   ```sql
   select extversion from pg_extension where extname = 'vector';
   select has_table_privilege('anon', 'public.zntx_records', 'SELECT') as anon_read,
          has_table_privilege('authenticated', 'public.zntx_records', 'SELECT') as authenticated_read,
          has_table_privilege('service_role', 'public.zntx_records', 'SELECT') as server_read;
   ```

   Expect `false, false, true` for the three grants. Verify a private authenticated user's operations through the application. Use a second account and an administrator to confirm that known foreign record IDs still return a private data error.
3. Enable email confirmation. Disable public and anonymous signups and leave unused sign-in providers off. Set the Supabase Site URL to the exact HTTPS address. Use a six-digit code with a short expiry such as 10 minutes. Install [Invite user](../deployment/beta/invite.html) and [Magic link or OTP](../deployment/beta/sign-in.html) templates. Configure approved custom SMTP with a verified sender domain, calibrate the provider's rate limit and verify delivery to authorized test inboxes. The coordinator invites the first researcher after the checklist. [Supabase email templates](https://supabase.com/docs/guides/auth/auth-email-templates), [Supabase SMTP setup](https://supabase.com/docs/guides/auth/auth-smtp)
4. Copy the examples into ignored files with private permissions. Fill the values in the table below through your approved secret store. Use independent secrets for the workspace, compatibility connection and processor connection. Generate a 32-byte workspace secret with `openssl rand -hex 32`. Keep it stable across restores because it derives existing workspace scopes.

   ```sh
   umask 077
   cp deployment/beta/compose.env.example .env.beta-compose
   cp deployment/beta/runtime.env.example .env.beta-runtime
   chmod 600 .env.beta-compose .env.beta-runtime
   beta_compose() {
     docker compose --env-file .env.beta-compose -f compose.private-beta.yaml -p scrapetx-beta "$@"
   }
   beta_compose config --quiet
   beta_compose build
   ```

5. After the release checklist and rollout approval, use the exact hostname for both `SCRAPETX_BETA_HOST` and `APP_ORIGIN`. Point DNS to the screened host. To use Caddy for public certificate issuance, map host 80 and 443 to Caddy's internal 8080 and 8443 using the Compose variables. Configure the bind IP and firewall for the intended access and keep `/data` and `/config` for Caddy. Verify the public chain, redirect, hostname and internal-route denial with a standard client. The defaults bind loopback and use high ports. [Caddy HTTPS options](https://caddyserver.com/docs/caddyfile/options)

   ```sh
   beta_compose up -d --wait
   beta_compose ps
   curl --fail --silent --show-error "https://beta.example.org/readyz"
   beta_compose exec legacy vina --version
   beta_compose exec backend python -m backend.app.beta.data invite-operator coordinator@example.org
   ```

   Use the configured real coordinator address in the last command. Sign in with the emailed code and open `/beta/admin`. Review storage, usage and worker health before inviting the cohort. Verify on the target CPU with the approved docking fixture and check the supplied Vina hashes. [AutoDock Vina 1.2.7 release](https://github.com/forlilab/AutoDock-Vina/releases/tag/v1.2.7)

### Configuration reference

| Setting | Scope and purpose |
| --- | --- |
| `SCRAPETX_BETA_HOST`, `APP_ORIGIN`, `SCRAPETX_BETA_BIND`, `SCRAPETX_BETA_HTTP_PORT`, `SCRAPETX_BETA_HTTPS_PORT` | Compose edge and exact browser origin. Validate externally before inviting people. |
| `SCRAPETX_BETA_BACKEND_ENV` | Private gateway-only environment file. |
| `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SCIENTIFIC_SUPABASE_SECRET_KEY` | Dedicated project and separate keys. The elevated key is server-only and limited to this deployment's services and dedicated database. |
| `SCRAPETX_INTERNAL_TOKEN`, `SCIENTIFIC_SERVICE_TOKEN` | Independent, strong service credentials. Use at least 32 random bytes for each. |
| `SCRAPETX_BETA_SECRET`, `SCRAPETX_BETA_ADMINS` | Stable workspace secret as 64 hex digits and one to five comma-separated operator emails. Role changes on restart invalidate the affected users' sessions. |
| `SCRAPETX_BETA_LIMITS`, `SCRAPETX_BETA_FREE_MIB` | JSON overrides for default limits and minimum free space in MiB. Admin changes persist in the control database. Default disk floor is 512 MiB. |
| `SCRAPETX_BETA_DATA_MOUNT` | Optional persistent workspace volume or bind mount. Provision a private dedicated filesystem writable by UID 1000 for bind mounts. |
| `AI_API_KEY`, `AI_MODEL`, `AI_FALLBACK_MODEL`, `SCIENTIFIC_EMBEDDING_MODEL` | Optional gateway-only Gemini key and model names. Leave the key blank in offline testing. Set `SCRAPETX_BETA_AI_ENABLED=1` in the Compose file's environment for compatibility features when the gateway Gemini key is configured. |
| `SCIENTIFIC_AI_INPUT_USD_PER_MTOK`, `SCIENTIFIC_AI_OUTPUT_USD_PER_MTOK`, `SCIENTIFIC_EMBEDDING_USD_PER_MTOK` | Optional USD rates for the configured model(s). Use the same pricing tier for primary and fallback or treat figures as approximations. Missing prices leave the estimate unavailable. |

The Compose file sets the native Python feature switches, fixes the gateway's trusted Caddy address and keeps compatibility private. Keep the private bridge subnet free on the target host. Set external provider credentials only for the scope and permissions approved for the pilot. The beta disables custom MCP connections and Mendeley's redirect flow. Existing local configurations retain their own connection behavior.

## Accounts, permissions and metering

Users sign in using a verified email and short-lived code. There is no open registration. The gateway stores only a digest of a random session token and sends the token in a host-only, secure, HttpOnly, SameSite Strict cookie. Sessions have a 30-minute idle timeout and an eight-hour overall lifetime. Sign-out revokes that session, including in other tabs that share it. Disabling an account revokes all its sessions. A worker can finish an already-running local step under its existing deadline. The disabled user loses access, queued work is stopped when workers check ownership, and further metered provider calls are denied.

Researchers can see their own usage, data and original files. Administrators can send or revoke invitations, enable or disable researchers, see account status and aggregate usage, and update quotas. The admin role grants no application route to read another account's papers, files or exports. Operators with Supabase, host or backup access remain privileged and should follow the approved procedure when handling data.

| Control | Default |
| --- | ---: |
| Research session starts and resumes | 8 per account per UTC day |
| Gemini requests, including actual retries and embedding calls | 16 per account and 100 across the beta per UTC day |
| Upload count and size | 20 submitted files per account per UTC day and 6 MiB per upload bundle |
| Storage admission | 128 MiB cumulative per account across main and practice scopes, plus an instance disk floor |
| Active research and scientific jobs across both queues | 3 queued or running per account |
| Docking submissions | 3 per account per UTC day with one compatibility worker lane |
| External provider requests | 200 per account and 1,600 across the beta per UTC day |

Resource allowances are reserved atomically. Retries and duplicate submissions can consume allowances. The lifetime storage budget meters incoming stored-payload requests and conservatively reserves bytes for public acquisition. Capacity alerts and a dedicated volume limit cover retained files and generated artifacts. Deletion preserves the record of capacity already consumed by the cohort's model and provider requests. Provider counters include controlled outbound attempts and one reservation for a PDF retrieval. PDF redirects and provider response sizes have separate bounds. Gemini token totals come from provider metadata where present. Prices are estimates from configured rates. Requests that lack token receipts still consume quota. Metering records capture usage totals without document content, prompts or credentials.

### Account endpoints

| Endpoint | Contract |
| --- | --- |
| `GET /api/beta/session` | Returns beta mode and a signed-in account summary if present. |
| `POST /api/beta/code`, `POST /api/beta/verify` | Request an authorized code or verify an invitation or returning session. Token exchange stays on the backend. |
| `POST /api/beta/logout`, `GET /api/beta/usage` | End the current session or read its account's current-day counters and lifetime admission usage. |
| `GET /api/beta/account/export`, `DELETE /api/beta/account` | Stream a bounded ZIP of owned research and files, or queue deletion after exact email confirmation and revoke access. |
| `GET /api/beta/admin/status`, `POST/DELETE /api/beta/admin/invitations` | Operator status and aggregate usage, and invitation decisions. |
| `PATCH /api/beta/admin/accounts`, `PUT /api/beta/admin/limits` | Operator account enable/disable and quota changes. |

The export includes owned server-side records, originals and available artifacts. It excludes access credentials, external account metadata held as secrets, embedding caches and device-local changes. Standard per-report exports remain available. Administrative decisions are recorded without scientific content. Request logs are limited to route family, method, status, duration and request ID.

## Backup, deletion and rollback

1. Close ingress for maintenance and stop the gateway, Express worker and processor. Capture a coordinated database snapshot including Auth plus the whole workspace volume and the matching secret version. Store encrypted copies off-host with a controlled retention policy. Supabase database backups cover PostgreSQL and Auth, while uploaded originals in this architecture are in the workspace volume. [Supabase backup coverage](https://supabase.com/docs/guides/platform/backups)
2. For a volume backup, find the mounted volume name from the backend container. The example assumes `scrapetx-beta_workspace`. Record the commit, image identities, secrets version, time and snapshot pair together.

   ```sh
   umask 077
   beta_compose stop edge backend legacy scientific-service
   docker run --rm --network none -v scrapetx-beta_workspace:/verify:ro \
     --entrypoint tar node:24-bookworm-slim -C /verify -czf - . > workspace.tar.gz
   ```

3. Restore PostgreSQL and the volume into disposable targets first. In local validation, a custom-format `pg_dump` was loaded with `pg_restore --exit-on-error` into a separate empty database. The Auth and app records matched, and pgvector and the browser role grants were present. Extract the volume into a fresh private volume, compare file hashes and run `PRAGMA integrity_check` on SQLite files. Verify permissions, private file access, pending jobs and account exports before cutover.
4. Users can request deletion under **Beta account**. Schedule the operator purge during a maintenance window and work only from a queued, verified request shown in the account roster. Stop edge, gateway and workers before running it. The purge removes the owned database records, private files and scoped local data along with the Supabase Auth account. Apply the agreed backup retention policy to older copies and replay outstanding deletion requests before restoring service from an older snapshot.

   ```sh
   beta_compose stop edge backend legacy scientific-service
   beta_compose run --rm --no-deps backend python -m backend.app.beta.data purge '<verified-account-uuid>'
   beta_compose up -d --wait
   ```

5. To roll back, close ingress and preserve the current snapshot pair for investigation. Roll back to a previously verified **authenticated** image set with its compatible database and volume. If rollback requires a pre-beta build, keep it on loopback for recovery and keep remote access closed. Reopen only after checking readiness, authorized access, an unrelated account's isolation and the deletion queue. The [Python-first rollback guide](python-backend.md#rollback) covers local architecture recovery.

## Researcher evaluation

Start with 5–10 invited researchers and the three projects under **Getting started**. Use the invitation code to sign in. Choose one practice project and note the start and finish time. The [researcher task guide](private-beta-preparation.md#independent-researcher-tasks) and [fixture sources](../fixtures/beta/README.md) document what is public, what is synthetic and what a successful result should show.

| Practice task | Check |
| --- | --- |
| Literature research and report | Open the supporting passage from a claim, check source identity and see whether the passage actually supports it. Reopen the saved report and check its export. |
| Formulation and statistical analysis | Confirm dataset provenance, units and the deterministic result against the fixture. Record whether uncertainty and missing data were handled clearly. |
| Chemical intelligence and graph | Compare the displayed structures and source records, open relationship evidence and inspect how reviewed and proposed links are labeled. |

Record task completion, elapsed time, result correctness, citation accuracy, traceability, failures, confusion and a voluntary satisfaction score. For Gemini-assisted tasks, record the change in provider-reported tokens from **Beta account** and the configured cost estimate. Record missing receipts as unavailable. Testers can choose to download the voluntary feedback file and share it with the coordinator. Collect only agreed evaluation data, avoid raw uploads and screenshots with private content, and aggregate feedback before sharing results. These rehearsals used fixture users and do not constitute independent researcher validation.

## Remote beta release checklist

| Area | Decision before remote access |
| --- | --- |
| Container advisories | The minimal edge image copies the pinned Caddy binary and CA bundle. Docker Scout went from 27 edge findings to 10, with three high and zero critical findings in the final edge image. Review the embedded go-jose, x/net and compress advisories against an updated upstream build. The Debian gateway and processor retained 10 high findings each. Express retained four. These findings require remediation or documented target-specific security review before remote access. The [advisory inventory](beta-advisories.csv) and [Debian package tracker](https://security-tracker.debian.org/tracker/source-package/openssl) support that review. |
| Host and HTTPS | Verify OS patching, encrypted storage, Docker network isolation and service-only routes from outside the host. Verify DNS, certificate renewal, real port mapping, provider firewall, monitoring and bounded resource recovery. |
| Hosted Supabase and SMTP | Have an authorized operator apply the migrations and grant overlay to a dedicated project. Verify account scoping, a real SMTP invite and login, signed-in exports, deletion, PostgREST and pgvector. Rehearse restore with encrypted backup storage and the agreed retention window. |
| Scientific workload | Linux ARM64 Vina startup was verified in the beta image. Run the tutorial proof and concurrency tests on the target host architecture. Confirm memory limits, disk usage, cancellation and safe retry under that load. |
| Credentialed integrations | Leave Gemini, SerpAPI and Zotero off for remote use until tested with approved accounts, data-use requirements and spending controls. Mendeley needs a beta-compatible redirect consent flow and an authorized test account. Public literature services retain existing timeouts and fallback behavior. |
| Untrusted content | Keep reviewed evidence and file limits in place. Existing source processing treats document text as data and separates proposals from findings. Validate representative prompt injection and hostile-file fixtures on the target before expanding uploads or permitting confidential material. |
| People and policy | Agree on the named operators, retention, approved data, incident response and participant feedback. Remote onboarding and independent scientific validation remain pending. |

## Regression checks

- **Automated** — 294 Node tests, 86 gateway Python tests and 30 processor Python tests passed. The separate isolated PostgreSQL integration passed pgvector retrieval and workspace checks. The production build and both local production startup paths passed. The build still reports large optional frontend chunks. Both npm advisory scans found zero known findings.
- **Browser** — The HTTPS stack used actual Supabase invitation and sign-in emails delivered to a local Mailpit inbox. The test confirmed private files, administrator boundaries, cross-tab logout, researcher disable, export integrity, upload and docking limits, and all three practice projects. The ordinary-mode browser sweep checked 34 routes and the project, report, statistics and evidence-linked research journeys.
- **Recovery** — Docker readiness tracked unavailable services and recovered after restart. Independent PostgreSQL and workspace volume restores matched their inputs. A real disposable account purge removed its Auth row, original files and scoped research and lab rows while preserving another researcher's rows. Direct laboratory deletion remains denied to the regular service role.
- **Provider accounting** — A simulated Gemini response verified token and cost accounting. Live invoices, hosted SMTP deliverability and credentialed connector behavior remain target-environment checks.

```sh
npm test
backend/.venv/bin/python -m unittest discover -s backend/tests
(cd scientific-service && .venv/bin/python -m unittest discover -s tests)
npm run build
npm run verify:backend
npm run verify:production
BACKEND_TEST_PYTHON=1 npm run verify:production
```

Only use disposable environments for the integration probes. For an HTTPS browser rehearsal, start a fresh local Supabase stack with the same auth settings and code templates, a loopback Mailpit inbox and the beta grant overlay. Override Caddy with [the local config](../deployment/beta/Caddyfile.local) and trust its disposable CA for HTTP checks. Basic smoke tests should cover the known invite, expired or revoked invite, login, abuse limits, second account, account export, service restart and queued purge.

```sh
NODE_PATH=.tools/beta/node_modules node scripts/verify-private-deployment.cjs \
  https://localhost:5467 http://127.0.0.1:58024
```

The loopback runner uses fixture addresses with the reserved `.test` suffix. Set `RETURNING_BETA_OPERATOR=1` for repeat runs and `BETA_PROFILE=1` to sample authenticated read latency. Use the existing [isolated Supabase and UI regression commands](private-beta-preparation.md#repeat-the-checks) for the underlying scientific features.
