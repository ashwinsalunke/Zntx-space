# ScrapeTx production beta release gate

This is the historical Phase 7.8 assessment at `90e46de`. The subsequent [Hostinger release verification](hostinger-release-verification.md) records the resolution of the Caddy high advisory and the latest release checks. Use the [Hostinger deployment runbook](hostinger-vps.md) for Ubuntu 24.04 and future updates.

Phase 7.8 prepares an invite-only, single-host Linux deployment. The current release is **blocked for remote invitations**. The patched edge still has a high-severity dependency advisory. Public HTTPS, hosted Supabase, and live SMTP checks remain open. Use public or synthetic research inputs in the beta.

## Container security

The four-service production configuration continues to serve React through FastAPI and keeps Express, the scientific processor, and the docking engine on private networks. The gateway and workers use pinned Debian 13 bases. Python dependencies are built in separate stages, and the final Node runtime contains the Node binary and production modules without npm or the build toolchain. The edge builds the pinned Caddy release with Go 1.27.4 and patched x/net and compress dependencies. It ships its static executable and CA bundle. Runtime identities have no root privileges. [Debian 13 support](https://www.debian.org/releases/trixie/) · [Caddy release](https://github.com/caddyserver/caddy/releases/tag/v2.11.9) · [xcaddy behavior](https://github.com/caddyserver/xcaddy#custom-builds)

| Production image | Phase 7.7 findings | Phase 7.8 findings | High or critical after changes |
| --- | ---: | ---: | --- |
| Caddy edge | 10 | 6 | 1 high |
| FastAPI | 73 | 28 | 0 |
| Express and Vina | 52 | 28 | 0 |
| Scientific processor | 73 | 28 | 0 |

These are unique advisory counts **per image**, reported by Docker Scout 1.25.0 on Linux ARM64. Debian findings overlap between images. The unfiltered [advisory inventory](production-container-advisories.csv) records all 36 distinct package and advisory combinations, installed and available fixed versions, applicability, mitigations, and residual risk. Both npm audits reported zero known vulnerabilities. Inventory results are time- and architecture-specific.

The remaining high finding is **CVE-2026-116587** in the embedded go-jose v3.0.5. The advisory requires untrusted JWK parsing. The shipped routes expose neither a JOSE endpoint nor a JWT authentication plugin, and Caddy’s admin interface is off. Caddy still includes the affected code through certificate tooling. No patched v3 release was listed in the scan. Keep this as a release blocker pending a patched edge or documented owner review of the exact deployed binary and paths. [Upstream go-jose advisory](https://github.com/go-jose/go-jose/security/advisories/GHSA-mgcc-cww5-fp2q)

Debian 12 remains the tested rollback base from Phase 7.7 and is now in LTS. Debian 13 was selected for its active support and better scan result. A musl base for Python would require independent wheel and native ABI verification for RDKit, SciPy and the optional recognition tools. The approved release image should be scanned again on the target architecture before exposure. [Bookworm support transition](https://www.debian.org/News/2026/20260712)

### Scientific runtime evidence

- RDKit 2026.09.3, Pandas 3.1.2, SciPy 1.18.1 and Statsmodels 0.15.0 imported in the Linux ARM64 production processor. The real-data-safe scientific fixtures covered extraction, statistics, graph, lab, and evidence-linked research. All three authenticated practice projects passed.
- AutoDock Vina 1.2.7 ran the checked-in public tutorial on one Linux ARM64 CPU, fixed seed 42 and two output modes. It wrote a valid pose file. Re-run that fixture on the eventual deployment architecture before allowing docking workloads.
- The default processor retained the optional recognition fallback and existing contract tests. The separate Debian 13 ARM64 worker ran DECIMER 2.8.1 and TensorFlow 2.20.0 CPU-only, with the approved checkpoint mounted read-only and networking disabled. A licensed caffeine figure crop matched its reference InChIKey. This is a runtime smoke test on one crop. Qualify a broader fixture set and measure target-host memory before enabling optional recognition for researchers.

## Infrastructure and cost

An authenticated saved-record test through the patched edge and local Supabase completed 24 requests with four in flight at **29.4 ms p95** over HTTPS. The restored stack used approximately 46 MiB for FastAPI, 84 MiB for Express, 53 MiB for the processor, and 15 MiB for Caddy in a healthy snapshot. Those are short fixture measurements. An earlier authenticated practice exercise sampled up to about 259 MiB for the processor. Worker, large PDF and backup bursts will be higher.

| Scenario | CPU, memory and storage | Estimated monthly USD |
| --- | --- | ---: |
| Minimum for a staggered pilot | 2 vCPU, 4 GB RAM, 40 GB SSD with prebuilt images and encrypted backups stored separately | VPS from $6.49 plus database |
| Recommended first remote cohort | 4 vCPU, 8 GB RAM, approximately 80 GB SSD. Build or scan on a separate runner with sufficient scratch space. | VPS examples $9.99 on x86 or $12.49 on ARM64, plus database |
| Dedicated managed PostgreSQL and Auth | Supabase Pro planning baseline with managed daily database backups | From $25 |
| Example Gemini workload | 1,000 standard Flash-Lite calls averaging 5,000 input and 500 output tokens | About $2 |

Plan for **$31–38/month for the server and database** before email, domain, backups, IPv4, tax, and AI. These are illustrative EU prices and token costs. Choose the approved region, check availability, and reconcile actual invoices. Keep a volume capacity limit outside the container, reserve headroom for compressed and restored copies, and alert on the lower of the host and application storage floors. [Hetzner regional rates](https://docs.hetzner.com/general/infrastructure-and-availability/price-adjustment/) · [Supabase pricing](https://supabase.com/pricing) · [Gemini rates](https://aistudio.google.com/docs/pricing#gemini-3.1-flash-lite)

## Server security and deployment

1. Prepare a patched Linux host with working console recovery, key-only operator accounts, restricted Docker access, a verified public DNS name, and disk encryption. Shut off public ingress during setup. At the provider firewall, admit web traffic on TCP 80 and 443 and SSH only from the approved operator network. In this configuration Caddy serves HTTP/1.1 and HTTP/2 over TCP. Check both IPv4 and IPv6 accessibility for the actual host. [Docker packet filtering](https://docs.docker.com/engine/network/packet-filtering-firewalls/)
2. Adapt [the nftables rules](../deployment/beta/nftables.example.nft) to the actual external interface and operator CIDR. Load the file as a dedicated table alongside the host and Docker rules. The IPv4 documentation address is a placeholder. Configure explicit operator IPv6 access only if required. Open a second key-authenticated operator session and keep console access before adjusting SSH. The local Linux packet rehearsal accepted 80 and 443, accepted SSH from its operator address, and filtered SSH and the private service port from a second address.

   ```sh
   sudo nft --check -f /etc/scrapetx/ingress.nft
   sudo nft -f /etc/scrapetx/ingress.nft
   sudo nft list table inet scrapetx_ingress
   sudo install -m 0644 deployment/beta/sshd-hardening.conf /etc/ssh/sshd_config.d/05-scrapetx-beta.conf
   sudo sshd -t
   sudo sshd -T
   sudo systemctl reload ssh
   ```

   Enroll the operator in `scrapetx-ops` and confirm that the effective SSH policy includes public-key authentication, disabled password and root login, and disabled forwarding. Test a new allowed connection and a disallowed connection before closing the original session. Use the operating system's normal persistent nftables include and the correct SSH service name on the approved host.
3. Configure [the beta runtime and Compose environment](private-beta-deployment.md#configuration-reference) from the two repository examples. Use independent secrets, an exact HTTPS origin, the dedicated Supabase project, and a stable workspace secret stored separately. Give the runtime secrets files owner-only permissions. For a real hostname set the public listener ports only after approval. An encrypted dedicated workspace filesystem should be writable by UID 1000.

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

4. After the release gate and owner approval, set `SCRAPETX_BETA_BIND=0.0.0.0`, `SCRAPETX_BETA_HTTP_PORT=80` and `SCRAPETX_BETA_HTTPS_PORT=443` in the Compose environment for IPv4 ingress. Set `SCRAPETX_BETA_HOST` and `APP_ORIGIN` to the approved hostname and exact HTTPS origin. Verify IPv6 separately before publishing an AAAA record. Persist `proxy-data` and `proxy-config`. Only Caddy publishes ports. The other services use authenticated callers and a fixed trusted edge address. The gateway readiness and the worker health checks run within the stack. Service restart policy is `unless-stopped`. Readiness alerts should prompt investigation of dependencies and disk usage before an operator restarts active jobs.

   ```sh
   beta_compose up -d --wait
   beta_compose ps
   beta_compose port edge 8443
   BETA_HOSTNAME=beta.example.org # Use the approved hostname.
   curl --head "https://$BETA_HOSTNAME/"
   curl --fail "https://$BETA_HOSTNAME/readyz"
   openssl s_client -connect "$BETA_HOSTNAME:443" -servername "$BETA_HOSTNAME" \
     -verify_hostname "$BETA_HOSTNAME" -verify_return_error </dev/null | openssl x509 -noout -checkend 1209600
   ```

   From outside the host, verify the HTTP redirect, valid HTTPS chain and hostname, HSTS, content and permissions headers, body rejection above 12 MiB, cookie flags, and cross-origin denial. Confirm internal service ports are inaccessible. Keep the private ACME state volume in operational backups and rehearse renewal. The production edge passed the [isolated ACME runner](../scripts/verify-beta-tls.sh) using Pebble 2.10.3. The client verified the chain and hostname for both certificates, observed a different serial after automatic renewal, and received an HTTP 308 redirect. Verify public DNS and renewal in the target environment before opening invitations. [Caddy automatic HTTPS](https://caddyserver.com/docs/automatic-https) · [Pebble](https://github.com/letsencrypt/pebble)

## Hosted Supabase migration

Use a new, authorized private-beta project in the approved organization. Eight ordered base migrations and the opt-in grant overlay were applied to an empty disposable PostgreSQL 17 Supabase stack. The [read-only database check](../deployment/beta/verify-database.sql) verified all 15 protected relations, browser denial for application routines, the separate lab purge grant, and pgvector in `extensions`. The isolated pgvector integration also passed real cosine search and scoped caching. Standard browser workspace grants from earlier phases intentionally remain in the base migrations for standalone deployments. The private-beta overlay removes them in the dedicated beta environment.

For the approved hosted migration, capture a backup and use a fresh, private CLI work directory. Set `BETA_PROJECT_REF` from the approved project's dashboard and validate the account and organization before running the commands. These commands use the Supabase CLI 3.5.0 form.

```sh
umask 077
stage_dir="$(mktemp -d)"
npx --yes supabase@3.5.0 init --workdir "$stage_dir"
mkdir -p "$stage_dir/supabase/migrations"
cp supabase/migrations/*.sql "$stage_dir/supabase/migrations/"
cp deployment/beta/20261206120520_beta_workspace_server_role.sql "$stage_dir/supabase/migrations/"
npx --yes supabase@3.5.0 migration list --workdir "$stage_dir" --remote="$BETA_PROJECT_REF"
npx --yes supabase@3.5.0 db push --workdir "$stage_dir" --remote="$BETA_PROJECT_REF" --skip-vault --dry-run
```

After reviewing the expected versions and obtaining explicit approval for that project, run the same `db push` command with `--dry-run` removed. Then repeat `migration list`, run `supabase db advisors --type security --remote="$BETA_PROJECT_REF"`, and use the verified direct database connection for the catalog check.

```sh
PGSERVICE=scrapetx-beta-owner psql -v ON_ERROR_STOP=1 -f deployment/beta/verify-database.sql
```

Configure that PostgreSQL service in the operator's secure local connection settings. Test direct signup denial, isolated researcher reads and writes, authorized originals and account erasure against a staging snapshot. Keep uploaded data in the private application volume and back it up separately from PostgreSQL. The restored app should use the original workspace secret and the restored environment's appropriate service keys. [Supabase CLI reference](https://supabase.com/docs/reference/cli/introduction) · [Database backups](https://supabase.com/docs/guides/platform/backups)

## SMTP and invitation security

Use custom SMTP from an approved provider with a verified sender and its required SPF, DKIM, and DMARC records. In the dedicated project's Auth settings disable public and anonymous signup, require email confirmation, and set the Site URL to the exact HTTPS origin. Configure six-digit codes and an appropriate short OTP lifetime. A 10-minute production setting is an initial operating assumption. Use the [invitation template](../deployment/beta/invite.html) and [returning sign-in template](../deployment/beta/sign-in.html). Send mail only to approved test accounts during deliverability verification. [Supabase SMTP](https://supabase.com/docs/guides/auth/auth-smtp) · [Email templates](https://supabase.com/docs/guides/auth/auth-email-templates)

The browser rehearsal used real local Supabase and Mailpit. It verified invited activation, first use, rejection of a used code, rejection after the 60-second fixture expiry, account disable, fresh-code recovery and cross-tab logout. A direct signup request to the disposable Supabase Auth service was rejected. The app uses passwordless recovery by email code. Per-peer, per-address and global quotas limit code requests. Delivery takes place after the generic reply, and an unknown address receives the same reply without initiating mail. Treat mailbox access as an authentication factor and require MFA for operator mailboxes. Live SMTP and external accounts remain pending credentials.

## Workload and cost controls

The first release profile keeps the existing limit of 16 Gemini requests per account or 100 across the beta per UTC day. It also reserves from a default budget of 2 million tokens per account and 8 million across the beta. The gateway reserves capacity before the network call, uses the provider's actual token metadata when available, and applies each receipt once. Reservations hold conservative capacity when metadata is absent or a call fails. An unusually large provider receipt can consume the remaining allowance, so provider-side billing and quota controls are also needed.

The quota includes primary and fallback model attempts. Existing validation bounds request sizes, retry count, output, and concurrency. There is no extra provider call to count prompt tokens. The admission estimate uses request size and an output and reasoning allowance. It is separate from token usage and dollar estimates. Cost checks used simulated provider metadata. Live Gemini invoice and rate reconciliation remain pending credentials.

The browser sent four simultaneous authorized uploads with one allowance left. One succeeded and three returned 429. Limits also cover new or resumed research sessions, concurrent scientific queues, docking submissions, bytes admitted for storage, and external provider requests. The application enforces per-account ingress limits and a physical free-space threshold. A dedicated volume quota and host alerts constrain retained files and generated output.

## Monitoring, backup, and rollback

From the private operator host, run the checked-in monitor using the same Compose project and environment. The command returns aggregate readiness, container CPU/RAM and restart state, free disk, queue counts, API and provider failure totals, budget usage and backup age. It uses the private health route from inside the gateway container. Logs and output omit documents, prompts, user names and credentials. Alert on persistent readiness failure, resource saturation, rising failures, unexpectedly high model usage or stale backups. Notify the operator instead of automatically restarting running jobs.

```sh
python3 scripts/private-beta-status.py \
  --env-file .env.beta-compose --project scrapetx-beta \
  --backup-manifest /srv/scrapetx/backups/latest.json
```

Pair the database export and the encrypted workspace volume archive with a manifest containing `version` 1, a UTC ISO-8601 `capturedAt`, `databaseSha256`, and `workspaceSha256`. Sign off on the pair, document retention, and store it off-host. The monitor checks freshness and manifest structure. Verify the archive hashes during every recovery rehearsal.

For a coordinated backup quiesce ingress, gateway and workers. Capture a database backup including Auth and the whole private volume. Sample commands for an already authorized connection follow. The backup volume is mounted read-only in the archive helper.

```sh
umask 077
beta_compose stop edge backend legacy scientific-service
PGSERVICE=scrapetx-beta-owner pg_dump --format=custom --file=postgres.dump
docker run --rm --network none --entrypoint tar \
  -v scrapetx-beta_workspace:/snapshot:ro node:24-trixie-slim -C /snapshot -czf - . > workspace.tar.gz
sha256sum postgres.dump workspace.tar.gz
```

Restore into a separate database and volume first. The local rehearsal restored both snapshots together, checked the PostgreSQL rows and SQLite integrity, and started a second HTTPS deployment. The original researcher reauthenticated and reopened the archived project and CSV. The original stack then purged a different queued account and preserved the independent researcher's record. The monitor detected a stopped worker and returned to healthy after it restarted.

Before opening a restored stack, stop ingress and workers, clear restored app sessions with the command below, and replay later account disables, revoked invitations and deletion requests. Let the snapshot's remaining OTP lifetime elapse before inviting users to request fresh codes. Keep the original workspace HMAC secret so restored research remains addressable.

```sh
beta_compose stop edge backend legacy scientific-service
beta_compose run --rm --no-deps backend python -m backend.app.beta.data clear-sessions
beta_compose up -d --wait
```

For rollback, close ingress and preserve the failed release's backup pair for investigation. Use the last reviewed authenticated image set and compatible data pair. The Phase 7.7 Compose stack is a recovery fallback for isolated review while its advisories are open. A pre-beta build stays on loopback. Recheck login, original-file ownership, backup integrity, account revocations and queued scientific jobs before any approved cutover.

## Regression results

| Check | Local result |
| --- | --- |
| Node and Python test suites | 294 Node tests and 121 Python unit tests passed, including 91 gateway and 30 processor tests. The isolated pgvector check ran separately. |
| Build and production parity | Production bundle passed with the existing optional-chunk warning. Express and FastAPI production startup and record, provider, cancellation, DOCX and PPTX parity passed. |
| Scientific data and workflows | SQLite and isolated Supabase suites passed. All three HTTPS practice projects passed. RDKit and other shipped worker libraries imported. Linux Vina ran the fixed-seed tutorial. |
| Account and browser security | Verified email, single-use and expired codes, administrator separation, private originals and exports, upload concurrency, mobile logout and queued erasure passed. |
| Restore and failure recovery | The combined PostgreSQL and volume restore reopened a project and private original through fresh HTTPS login. Private status showed worker failure and recovery. |
| Network policy | SSH syntax and effective settings, nftables syntax, and isolated packet policy passed. Caddy issued and automatically renewed a trusted certificate with Pebble. |
| Optional DECIMER | The separate network-disabled Debian 13 ARM64 worker matched the checkpoint's expected caffeine identity on a licensed figure crop. |

## Release checklist

| Requirement | Status | Evidence or remaining action |
| --- | --- | --- |
| Current production image security | Requires owner approval | High-severity go-jose v3 remains in the edge. Patch it or record an owner security decision after exact-binary review. |
| Alternative runtime and native dependencies | Verified | Pinned Debian 13 builds, scientific imports and Vina fixture ran on Linux ARM64. |
| Optional DECIMER checkpoint on Linux | Verified | CPU-only smoke test passed on one licensed crop. Broader scientific validation and target sizing are separate from this launch check. |
| Service isolation, local HTTPS and cookie security | Verified | Loopback TLS, private ports, admin boundaries, state change origin checks and private data tests. |
| Local ACME issuance and automatic renewal end to end | Verified | Production edge, isolated Pebble CA, hostname and trust validation, HTTP redirect, and renewed serial. |
| Public DNS, certificate renewal, firewall and SSH | Pending target-host verification | Check approved hostname, trust chain, renewal, external ports, Docker firewall interaction and the operator recovery session. |
| Migration ordering, grants and pgvector | Verified | All nine migrations applied on disposable Supabase. Catalog checks, scientific pgvector tests and authenticated workflows passed. |
| Hosted migration and link to Supabase | Requires owner approval | Back up and review the dedicated project and grant change before applying. |
| Live email and provider cost validation | Pending credentials | Custom SMTP, Gemini billed usage and any approved credentialed integrations require dedicated test accounts. |
| Passwordless account recovery and invitation abuse controls | Verified | Fresh-code recovery, actual expiry, single-use enforcement and non-enumerating code request responses were checked locally. |
| Resource admission, private status and backup restoration | Verified | Concurrent request rejection, deterministic token receipts, worker restart and coordinated restore passed locally. |
| Host resource margins, storage alerts and backup schedule | Pending target-host verification | Measure expected cohort and worker load, configure encryption and alerting, and rehearse the target backup plan. |
| Remote invitations and beta rollout | Requires owner approval | Complete the outstanding security and host checks and approve the researcher cohort. |
