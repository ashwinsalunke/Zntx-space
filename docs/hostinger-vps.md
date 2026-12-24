# Hostinger Ubuntu 24.04 private beta

This runbook prepares a single Hostinger KVM VPS for a small invited cohort. Use an Ubuntu 24.04 x86_64 image. The initial planning choice is at least 2 vCPU, 8 GB RAM and 80 GB disk. Prefer 4 vCPU for simultaneous scientific jobs. The Phase 7.8 ARM64 measurements support a staggered pilot, but the actual VPS needs x86_64 builds, scans, native-library checks and a load rehearsal before invitations. Optional DECIMER requires separate memory qualification. [Measured workload and costs](production-readiness.md#infrastructure-and-cost)

The React build is served by FastAPI. Caddy is the sole public listener. Express, Vina and Python scientific workers stay on private Docker networks. PostgreSQL, Auth and pgvector use a dedicated Supabase project. Files, local account state and credentials live in a persistent private workspace. Initial use is restricted to public and synthetic research data.

## Install Docker on the approved host

Run these commands on a fresh Ubuntu 24.04 VPS after purchase and target-host approval. Use an operator with sudo and SSH keys. Keep the Hostinger console and a second working SSH session while hardening access. Enable automatic Ubuntu security updates. Docker group membership is equivalent to privileged host access.

```sh
sudo apt-get update
sudo apt-get install -y ca-certificates curl git openssl unattended-upgrades
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
sudo tee /etc/apt/sources.list.d/docker.sources >/dev/null <<DOCKER
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: noble
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
DOCKER
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo systemctl enable --now docker
sudo docker version
sudo docker compose version
```

Use the Hostinger network firewall to allow SSH only from the operator's fixed IP/CIDR. Initially keep 80/443 closed until cutover approval. Only 80/443 will be opened to visitors. For Docker's default iptables backend, review the DOCKER-USER chain and external reachability. UFW alone cannot constrain published Docker ports. Apply an equivalent IPv6 policy before enabling IPv6 DNS. Adapt the checked-in SSH hardening file, create its `scrapetx-ops` group and add the operator before installation. Validate with `sshd -t` and `sshd -T`. [Docker Ubuntu installation and firewall guidance](https://docs.docker.com/engine/install/ubuntu/)

## Release checkout and private configuration

Keep the Compose project name `scrapetx-beta` for every release. Keep configuration and researcher files outside release directories. Replace the full commit below with the reviewed GitHub main commit from the release report.

```sh
sudo install -d -m 0755 /opt/scrapetx/releases
sudo git clone https://github.com/ashwinsalunke/Zntx-space.git /opt/scrapetx/repo
sudo install -d -m 0700 /etc/scrapetx /srv/scrapetx/backups
sudo install -d -m 0700 -o 1000 -g 1000 /srv/scrapetx/workspace
RELEASE=REPLACE_WITH_REVIEWED_FULL_COMMIT
sudo git -C /opt/scrapetx/repo fetch origin
sudo git -C /opt/scrapetx/repo worktree add --detach "/opt/scrapetx/releases/$RELEASE" "$RELEASE"
cd "/opt/scrapetx/releases/$RELEASE"
sudo install -m 0600 deployment/beta/compose.env.example /etc/scrapetx/compose.env
sudo install -m 0600 deployment/beta/runtime.env.example /etc/scrapetx/runtime.env
sudoedit /etc/scrapetx/compose.env /etc/scrapetx/runtime.env
```

Set the following in `compose.env`. Values marked as secrets come from the approved Supabase project or local cryptographic generation. Generate each independent 32-byte token with `openssl rand -hex 32`, store it directly in the protected file and encrypted recovery vault, and avoid shell history. Preserve the workspace secret across updates and restores.

| Variable | Production value |
| --- | --- |
| `SCRAPETX_RELEASE` | Full reviewed Git commit, matching the release directory |
| `SCRAPETX_BETA_HOST` | Approved subdomain such as `research.example.org` |
| `APP_ORIGIN` | Exact `https://research.example.org` origin |
| `SCRAPETX_BETA_BIND` | `127.0.0.1` during preparation, `0.0.0.0` after public exposure approval |
| `SCRAPETX_BETA_HTTP_PORT`, `SCRAPETX_BETA_HTTPS_PORT` | `80`, `443` |
| `SCRAPETX_BETA_BACKEND_ENV` | `/etc/scrapetx/runtime.env` |
| `SCRAPETX_BETA_DATA_MOUNT` | `/srv/scrapetx/workspace` |
| `SUPABASE_URL` | Dedicated beta project's HTTPS URL |
| `SUPABASE_PUBLISHABLE_KEY` | Dedicated publishable key |
| `SCIENTIFIC_SUPABASE_SECRET_KEY` | Dedicated server-only secret key |
| `SCRAPETX_INTERNAL_TOKEN`, `SCIENTIFIC_SERVICE_TOKEN` | Independent generated private service tokens |
| `SCRAPETX_BETA_EDGE_SUBNET`, `SCRAPETX_BETA_EDGE_IP` | Defaults from the example, after checking host network overlap |
| `AI_MODEL`, `AI_FALLBACK_MODEL`, `SCIENTIFIC_EMBEDDING_MODEL` | Approved provider models matching their configured prices |
| `SCRAPETX_BETA_AI_ENABLED` | `0` initially, `1` after provider setup and cost verification |

Set `runtime.env` with `SCRAPETX_BETA_SECRET` (stable 64 hex characters), `SCRAPETX_BETA_ADMINS` (approved operator emails), `AI_API_KEY` (server-only Gemini credential), and all three pricing variables from its example. Set `SCRAPETX_BETA_LIMITS` to the reviewed JSON limits and `SCRAPETX_BETA_FREE_MIB` to a storage floor with adequate headroom. The default limits include daily requests and tokens, session, upload, provider and job admission. Inspect and adjust through the administrator screen before enrollment. [Limit definitions](private-beta-deployment.md#configuration-reference)

## Database, email and subdomain

Before hosted migration approval, review the eight base migrations plus the beta grants overlay using the exact dry-run procedure. After approval, apply them to the dedicated beta project, run the read-only catalog checks, verify RLS, account erasure and independent researchers, and take a recovery snapshot. [Supabase migration commands](production-readiness.md#hosted-supabase-migration)

Disable public and anonymous signup in Supabase Auth. Set its site URL to the approved HTTPS origin and configure custom SMTP, the invitation/sign-in templates, SPF, DKIM and DMARC. Authenticate the configured operator by email, then create invitations in the beta administrator screen. The application uses single-use email codes for login and account recovery. Check real delivery, expiry and disabled-account rejection with explicitly authorized test addresses before enrolling researchers. [Email and invitation setup](production-readiness.md#smtp-and-invitation-security)

At the authoritative DNS provider, create an A record for the selected subdomain pointing to the VPS IPv4 address. Use a 300-second TTL for cutover. Preserve MX, TXT and existing service records. Add AAAA only after IPv6 firewall and listening behavior have been tested. With any DNS proxy, start in DNS-only mode for certificate issuance and origin testing. Caddy handles public certificate issuance and renewal using its persistent volumes. Port 80 must be reachable for its HTTP challenge. [Hostinger VPS domain guidance](https://www.hostinger.com/tutorials/how-to-point-domain-to-vps)

## Build and approved cutover

From the release directory, define this helper in the operator shell. Both Compose files resolve paths from the repository's base Compose file.

```sh
beta() {
  sudo docker compose --env-file /etc/scrapetx/compose.env \
    -p scrapetx-beta -f compose.private-beta.yaml -f deployment/hostinger/compose.yaml "$@"
}
beta config --quiet
beta build
```

On the target x86_64 image set, rerun vulnerability scanning, Vina and scientific native smoke tests, private service checks, restore and capacity checks. A missing scanner is an outstanding verification. Keep image tags for the current and previous reviewed commits. Build tooling and image caches need additional disk beyond normal runtime.

After database, mail and public exposure approval, set the bind address to `0.0.0.0`, apply the Hostinger firewall rules, verify DNS and start the stack.

```sh
beta up -d --no-build --wait
beta ps
HOSTNAME_TO_VERIFY=research.example.org
curl --fail --head "https://$HOSTNAME_TO_VERIFY/"
curl --fail "https://$HOSTNAME_TO_VERIFY/readyz"
sudo docker stats --no-stream
sudo ln -sfn "$PWD" /opt/scrapetx/current
sudo sh -c 'date -u +%FT%TZ > /srv/scrapetx/first-start.txt'
```

From outside the VPS, verify the redirect, chain and hostname, invite-only entry, secure cookies, API rejection before login, two-user isolation, administrator boundaries, original-file authorization and quota rejection. Confirm 5180, 5181, 8787 and database ports are unreachable. Rehearse renewal with the actual public hostname and monitor expiry. The disposable ACME check establishes local behavior only.

## Routine GitHub updates

Deploy to the VPS by running these commands manually. The repository root, backend and scientific service Vercel settings disable automatic deployment from `main`. Use a reviewed commit, preserve the same Compose project name, persistent bind mount and TLS volumes, and require separate approval for database changes. Run only one release at a time against the private volume.

1. Fetch GitHub and create the next immutable worktree as above. Save the previous `compose.env` and release commit in the protected backup location. Set `SCRAPETX_RELEASE` to the next commit, run `beta config --quiet`, then `beta build` in that next directory while the previous deployment runs. Build failure leaves the active containers running.
2. Complete the coordinated backup below. Keep ingress and workers stopped during any approved database migration. Inspect the migration diff and apply only reviewed migrations with a tested rollback/data-compatibility plan.
3. In the next worktree run `beta up -d --no-build --wait`. Verify login, evidence, original files, workspace isolation, exports and job behavior. Update `/opt/scrapetx/current` only after success. Keep the previous image tags and backup pair until the retention window closes.
4. If startup or checks fail, close ingress. Restore the previous protected environment file, enter the previous worktree and run the same `beta up -d --no-build --wait` command. If a schema or data change is incompatible, restore the coordinated pair to an isolated recovery environment first, validate it and obtain cutover approval. Record and replay account revocations and deletions that occurred after the snapshot.

## Coordinated backup and recovery

Use a PostgreSQL client compatible with the dedicated hosted database and a protected `PGSERVICE=scrapetx-beta-owner` definition and password file. Keep those operator credentials outside Git. Schedule encrypted off-host backups with a retention policy. Hostinger snapshots are supplementary to the paired database and workspace backups.

```sh
BACKUP=/srv/scrapetx/backups/$(date -u +%Y%m%dT%H%M%SZ)
sudo install -d -m 0700 "$BACKUP"
beta stop edge backend legacy scientific-service
sudo -E env PGSERVICE=scrapetx-beta-owner pg_dump --format=custom --file="$BACKUP/postgres.dump"
sudo tar -C /srv/scrapetx/workspace -czf "$BACKUP/workspace.tar.gz" .
sudo cp /etc/scrapetx/compose.env /etc/scrapetx/runtime.env "$BACKUP/"
sudo sh -c 'cd "$1" && sha256sum postgres.dump workspace.tar.gz > SHA256SUMS' sh "$BACKUP"
```

Capture the Caddy volumes `scrapetx-beta_proxy-data` and `scrapetx-beta_proxy-config` using a read-only archive helper. Encrypt the archives and configuration before transferring them off-host. Record UTC time, Git commit, image digests and archive hashes in the backup manifest described in the operational runbook. Check every command's exit status before restarting or proceeding with migration. A failed backup leaves the stack stopped for operator recovery.

Restore to a fresh database and workspace path. Verify SHA-256 hashes before `pg_restore` and archive extraction, preserve ownership 1000:1000 and mode 0700, restore the stable workspace secret and point the private runtime at the recovered database. With ingress stopped, run the session invalidation command, replay outstanding disables/deletions and verify fresh email login plus the original project, source file and export.

```sh
beta run --rm --no-deps backend python -m backend.app.beta.data clear-sessions
beta up -d --no-build --wait
```

Never remove data volumes as part of routine updates. The Git rollback tag marks the old source baseline, which predates beta authentication. The previous authenticated release and its compatible backup pair are the production recovery target. [Monitoring, paired restoration and rollback](production-readiness.md#monitoring-backup-and-rollback)

## Remaining approvals and host checks

Hosted schema changes, actual VPS provisioning, SMTP tests to real addresses, DNS edits and public exposure require the owner's approval. Validate the final x86_64 images and actual host security before invitations. Existing public/synthetic-data restrictions, external AI consent, workspace boundaries and usage limits remain part of the beta acceptance checks. See the accompanying release verification record for results from this development machine.
