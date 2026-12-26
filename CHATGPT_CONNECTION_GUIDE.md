# ChatGPT connection guide — ICFCMA 2027

This guide describes how to connect ChatGPT Agent / a custom MCP connector to the ICFCMA 2027 conference server.

Do not paste client secrets, access tokens, SMTP passwords, or bootstrap administrator credentials into chat, tickets, or git.

## Current deployment status

The server was verified locally on 26 December 2026.

| Item | Actual status |
|---|---|
| Local MCP endpoint | `http://127.0.0.1:8080/mcp` |
| Public HTTPS endpoint | Not deployed. Named Cloudflare Tunnel configuration is prepared in `CHATGPT_REMOTE_CONNECTION.md`, but public exposure stays off until administrator approval. |
| Transport | Streamable HTTP, stateless JSON responses |
| Authentication | OAuth 2.1 bearer tokens |
| ChatGPT cloud connection | Not completed. ChatGPT requires a reachable HTTPS URL. Localhost cannot be used as a public connector. |

## Endpoint URL

Local development:

```text
http://127.0.0.1:8080/mcp
```

After an approved HTTPS deployment, the endpoint must be:

```text
https://<approved-host>/mcp
```

Set these values to the approved public origin before any remote connection:

```text
ICFCMA_PUBLIC_BASE_URL=https://<approved-host>
ICFCMA_MCP_RESOURCE_URL=https://<approved-host>/mcp
ICFCMA_ALLOWED_HOSTS=<approved-host>
```

Health check:

```text
GET /api/mcp/health
```

OAuth discovery:

```text
GET /.well-known/oauth-authorization-server
GET /.well-known/oauth-protected-resource
GET /.well-known/oauth-protected-resource/mcp
```

## Authentication requirements

Unauthenticated `POST /mcp` returns `401` with a `WWW-Authenticate` challenge pointing at the protected-resource metadata.

Supported OAuth features:

- Authorization code + PKCE `S256`
- Dynamic client registration at `POST /oauth/register`
- Client ID Metadata Documents for `https://chatgpt.com/...` client IDs
- Client credentials for a pre-created confidential client
- Administrator login and consent at `/oauth/authorize`

Scopes:

- `conference:read` (required)
- `conference:write`
- `committees:write`
- `cms:write`
- `email:write`
- `approvals:read`

Write tools create pending approval records. An administrator must approve them in `/admin` before committee, CMS, email, or acceptance changes are applied.

## Exact local connection procedure

1. Start the server on the `development` branch:

```powershell
.\start-windows.ps1
```

2. Open `http://127.0.0.1:8080/admin` and sign in as the administrator.
3. Open **MCP / ChatGPT**.
4. Confirm `/api/mcp/health` reports `"ok": true`.
5. Create an MCP client only if you need a local bearer token for Inspector or a private tunnel. Copy the client ID, client secret, and access token once. They are not shown again.
6. Do **not** add `http://127.0.0.1:8080/mcp` as a public ChatGPT connector. ChatGPT remote connectors require HTTPS.

## Exact ChatGPT procedure after HTTPS approval

Do this only after a human approves public HTTPS hosting.

1. Use the approved HTTPS method only. For the named Cloudflare Tunnel, follow `CHATGPT_REMOTE_CONNECTION.md`. Reverse-proxy examples remain available:
   - `deploy/Caddyfile.example`
   - `deploy/nginx-https.conf.example`
   - `deploy/cloudflared/config.yml.example`
2. Confirm `https://<approved-host>/api/mcp/health` returns `"ok": true`.
3. Confirm `https://<approved-host>/.well-known/oauth-authorization-server` advertises `S256`.
4. In ChatGPT, add a custom MCP connector:
   - URL: `https://<approved-host>/mcp`
   - Authentication: OAuth
5. ChatGPT will discover protected-resource metadata, then either:
   - use CIMD (`client_id_metadata_document_supported: true`), or
   - register through `/oauth/register`
6. Sign in as the conference administrator on the consent page and approve the requested scopes.
7. After connection, ask ChatGPT to call `mcp_health` and `list_committees`. Treat tool output as the source of truth.

Optional local TLS for development only:

```powershell
.\start-https-local.ps1
```

This still binds locally and is not a public deployment.

## Available tools

Read tools:

- `search`
- `fetch`
- `list_submissions`
- `list_committees`
- `list_content`
- `list_publishers`
- `list_correspondence`
- `list_approvals`
- `edas_integration_status`
- `integration_status`
- `lookup_orcid_id`
- `lookup_doi`
- `search_scopus`
- `ask_local_ollama`
- `mcp_health`

Write tools (approval required):

- `request_committee_upsert`
- `request_committee_delete`
- `request_content_update`
- `request_email`
- `request_acceptance_tracking`

## Actual test results

Automated suite, 26 December 2026:

```text
.\.venv\Scripts\python.exe -m pytest -q
20 passed
```

Live local checks against `http://127.0.0.1:8080` on the same date:

| Check | Result |
|---|---|
| `GET /api/mcp/health` | HTTP 200, `ok: true`, `transport: streamable-http`, `database: ok`, `committee_members: 10`, `gmail_configured: false`, `public_deployment: false` |
| OAuth authorization-server metadata | HTTP 200, `S256` advertised, registration endpoint present, CIMD supported |
| Protected-resource metadata | HTTP 200, resource `http://127.0.0.1:8080/mcp` |
| Unauthenticated `POST /mcp` | HTTP 401 with `WWW-Authenticate` resource metadata |
| Administrator login | HTTP 200, role `admin` |
| MCP client creation | HTTP 200, client ID and access token issued (values omitted here) |
| MCP `initialize` | HTTP 200 |
| MCP `tools/list` | HTTP 200; required tools listed above were present |
| MCP `mcp_health` | HTTP 200, `ok: true`, `committee_members: 10`, `pending_approvals: 0` |
| MCP `list_committees` | HTTP 200, scientific committee records returned from the database |
| MCP `integration_status` | HTTP 200. Gmail `unconfigured`. EDAS `unconfigured`, `public_api: false`. Scopus `configured: false`. ORCID and Crossref public API mode. Ollama `ok`, model `qwen3:14b` available. |
| Live ORCID lookup `0000-0002-2995-5308` | HTTP 200, `status: ok` |
| Live Crossref lookup `10.1038/nphys1170` | HTTP 200, `status: ok`, title returned |
| Scopus search without API key | `status: unconfigured` |
| Gmail SMTP probe | `status: unconfigured` |
| ChatGPT cloud OAuth connection | Not tested. No approved public HTTPS host exists. |

## Integration honesty

- Gmail is not operational until SMTP credentials are configured and a probe succeeds.
- EDAS has no public REST API. The platform stores identifiers and imports spreadsheet exports only.
- Scopus is not operational until `SCOPUS_API_KEY` is set and a live search succeeds.
- ORCID and Crossref public lookups succeeded in the live checks above.
- Local Ollama responded during the live `integration_status` call.
- Similarity screening in this project is a local database comparison, not a commercial plagiarism service.

## Security notes

- Keep MCP on localhost until HTTPS deployment is approved.
- Write actions from ChatGPT remain pending until an administrator approves them.
- Audit logs record OAuth issuance, MCP health checks, and approval decisions.
- Never commit `.env`, `data/`, certificates, or tokens.
