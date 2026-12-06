# Run and deploy Zntx Space

## Local setup

Use Node 24 and Python 3.13. Install the Node dependencies and create `backend/.venv` with `backend/requirements.txt`. Copy `.env.example` to `.env.local` on a fresh checkout and run `npm run dev`. The UI opens on port 5173 and FastAPI listens on port 5180. For a built server, use `npm run build && npm start`. [Setup commands and configuration](python-backend.md)

## Supabase

Create a project and apply the tracked SQL migrations in `supabase/migrations/` in timestamp order. Set `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` on the server. Keep any scientific service secret in the server environment. [Storage modes and migrations](python-backend.md#database-and-storage)

The supplied Zntx Space project was configured and verified during development. For your own fork, use your own project. With empty Supabase settings, the same API uses SQLite in `.data/`.

No login UI is required: a cryptographically random 256-bit workspace key is stored in each browser. The API passes it in `X-Workspace-Token`; Postgres stores its hash and enforces row isolation with RLS. Possession of that key grants access to that workspace. Losing it loses access. Use the Integrations page to export backups or securely transfer the workspace key.

The capability model is suitable for simple personal research workspaces. It does not provide account recovery, named collaborators, audit-grade identity, or controlled study-data sharing. Do not treat it as a clinical records system.

Run `npm run verify:cloud` against the running API to check create/read/update, isolation, and token rejection. It creates and deletes only its own disposable verification record. The table also passed direct RLS tests for a missing token and a forged owner hash.

## AI

Set `AI_PROVIDER`, `AI_API_KEY`, and `AI_MODEL` in the server environment. Google-native mode uses `AI_PROVIDER=google`; compatible endpoints additionally use `AI_BASE_URL`. See [AI setup](ai-setup.md). The user chooses the provider and model; no key or model is preconfigured in source. AI sends supplied research text to that provider when requested, including automatic synthesis after a Deep Research query submitted from home. The interface uses the name ScrapeTx Ai.

## Personal library and search connections

Connect SerpAPI, Zotero, and Mendeley from Integrations. Credentials are stored in the encrypted local connector vault and scoped to the browser workspace. Preserve `.data/connector-vault.db` and `.data/connector-vault.key` together in secure operator backups. Even a Supabase deployment needs a persistent `.data/` volume for these account connections. Configure `APP_ORIGIN` and register the exact Mendeley callback displayed by the app. [Setup details](connections-and-verification.md) explain provider credentials, consent, pull-only synchronization, and deployment limits.

## MCP and legacy Zotero import

Personal connectors are restricted to one owner workspace. Compute the SHA-256 hash of your private workspace key locally and set it as `INTEGRATION_OWNER_HASH` on the server. Other browser workspaces cannot call those connectors. Never share the raw workspace key publicly.

The legacy owner-only Zotero browse endpoint still accepts `ZOTERO_USER_ID` and a read-only `ZOTERO_API_KEY`; the current UI uses the scoped library-sync connection instead. For remote MCP, set `MCP_SERVERS` to an array of `{id,name,url,tokenEnv}` entries and place bearer credentials in the named server environment variable. HTTPS Streamable HTTP servers are supported. Local HTTP requires `MCP_ALLOW_LOCAL=true`. Discovery lists declared tools; the UI permits explicit calls only for tools marked read-only. MCP OAuth onboarding and write tools are not implemented.

MCP and the legacy Zotero endpoint are owner-only. Do not put personal credentials into a shared MCP configuration without this ownership gate. The newer search/library connections use separate encrypted credentials for each browser capability workspace; they still do not provide named-user recovery or enterprise identity.

## Container deployment

Run Docker Compose with the environment and persistent volume described in the Python backend guide. The public entry point serves React and `/api`. Express and the scientific processor communicate on the private Compose network. Configure `APP_ORIGIN` to the public HTTPS origin and select a trusted proxy address if it sets forwarding headers. [Compose setup](python-backend.md#docker)

Use the [Phase 7.5 validation report](product-validation-beta.md) for the tested local beta setup, restoration checks and release acceptance criteria.

This repository includes the deployment artifact, but no public web hosting was provisioned. A running local server is reachable only from this Mac until you deploy it.

Public endpoints have basic in-process request and concurrency limits. A multi-instance public deployment needs a shared rate limiter and monitoring appropriate to its traffic, especially before enabling a paid AI key for visitors. Source databases enforce their own usage policies and quotas.

## External source terms

Source API access does not grant rights to redistribute all full texts. Open-access full text is fetched only through the fixed Europe PMC endpoint, with license metadata retained. Crossref and PubMed results may have missing abstracts. See [source documentation](api-sources.md).
