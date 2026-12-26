# ChatGPT remote connection — ICFCMA 2027

This document is the Phase 2 procedure for a named Cloudflare HTTPS tunnel.

Do not paste tunnel credentials, client secrets, access tokens, SMTP passwords, or administrator passwords into chat, tickets, or git.

## Current status (26 December 2026)

| Item | Actual status |
|---|---|
| Local MCP endpoint | `http://127.0.0.1:8080/mcp` |
| Restricted local gateway | `http://127.0.0.1:8081` after `START_AGENT.bat` |
| `cloudflared` | Not installed on this Windows machine |
| Administrator tunnel approval | Not present |
| Public HTTPS MCP endpoint | Not activated |
| ChatGPT remote connection | Not verified. Do not treat ChatGPT as connected. |

A public HTTPS MCP URL will be reported only after an administrator approves the named tunnel, the tunnel is started, and HTTPS checks succeed.

## What the public tunnel may expose

The named tunnel points at the localhost gateway on port 8081. The gateway forwards only:

- `/mcp`
- `/.well-known/oauth-authorization-server`
- `/.well-known/openid-configuration`
- `/.well-known/oauth-protected-resource`
- `/.well-known/oauth-protected-resource/mcp`
- `/oauth/authorize`
- `/oauth/token`
- `/oauth/register`
- `/api/mcp/health`
- `/static/oauth/oauth.css`

The tunnel and gateway must not expose:

- `/admin` and `/api/admin/*`
- `/portal`
- `/api/auth/*`
- `/api/docs`
- database files under `data/`
- Ollama on `127.0.0.1:11434`
- the local conference homepage, unless a later approved deployment explicitly publishes it

The existing English and Arabic conference pages remain on the local origin at `http://127.0.0.1:8080/` and `http://127.0.0.1:8080/ar.html`.

## Install cloudflared if missing

Detection on this machine:

```text
cloudflared: not found
```

Windows installation:

```powershell
winget install --id Cloudflare.cloudflared --exact
cloudflared --version
```

See `deploy/cloudflared/INSTALL_WINDOWS.md`. Do not create a public DNS route before approval.

## Administrator approval gate

`START_AGENT.bat` starts the local origin if needed and the restricted gateway. It does **not** start Cloudflare Tunnel unless `data/tunnel-approval.json` exists and all of the following are true:

- `approved` is `true`
- `hostname` is a real approved DNS name
- `tunnel_name` and `tunnel_id` are set
- named-tunnel credentials exist in `%USERPROFILE%\.cloudflared\`

Use `deploy/cloudflared/tunnel-approval.example.json` as the template. Keep the live approval file untracked.

Quick tunnels (`cloudflared tunnel --url`) are not supported.

## Named tunnel configuration

Example ingress: `deploy/cloudflared/config.yml.example`

After approval, the start script writes a local untracked `deploy/cloudflared/config.yml` that:

1. Sends only the allowlisted paths to `http://127.0.0.1:8081`
2. Returns HTTP 404 for every other path on the approved hostname
3. Returns HTTP 404 for any other hostname

The origin is then restarted with:

```text
ICFCMA_PUBLIC_BASE_URL=https://<approved-host>
ICFCMA_MCP_RESOURCE_URL=https://<approved-host>/mcp
ICFCMA_ALLOWED_HOSTS=<approved-host>
ICFCMA_PUBLIC_DEPLOYMENT=true
```

OAuth continues to require authorization code + PKCE `S256`, scoped bearer tokens, administrator consent, and pending approval for write tools.

Allowed ChatGPT redirect hosts remain `chatgpt.com` and `chat.openai.com`. The usual ChatGPT redirect URI is:

```text
https://chatgpt.com/connector_platform_oauth_redirect
```

## Operator commands

```powershell
.\START_AGENT.bat
.\AGENT_STATUS.ps1
.\TEST_AGENT.ps1
.\STOP_AGENT.bat
```

`STOP_AGENT.bat` stops the tunnel and gateway. The local conference site on port 8080 stays up unless you pass `-StopOrigin` to `STOP_AGENT.ps1`.

## Exact ChatGPT procedure after HTTPS verification

Do this only after `TEST_AGENT.ps1` reports successful HTTPS checks against the approved host.

1. Confirm `https://<approved-host>/api/mcp/health` returns `"ok": true`.
2. Confirm `https://<approved-host>/.well-known/oauth-authorization-server` advertises issuer `https://<approved-host>` and PKCE `S256`.
3. Confirm `https://<approved-host>/.well-known/oauth-protected-resource` advertises resource `https://<approved-host>/mcp`.
4. Confirm unauthenticated `POST https://<approved-host>/mcp` returns `401`.
5. Confirm `https://<approved-host>/admin` returns `404`.
6. In ChatGPT, add a custom MCP connector:
   - URL: `https://<approved-host>/mcp`
   - Authentication: OAuth
7. Complete administrator login and consent on `/oauth/authorize`.
8. Ask ChatGPT to call `mcp_health` and `list_committees`. Treat tool output as the source of truth.

Until those remote checks succeed, keep using the local guide in `CHATGPT_CONNECTION_GUIDE.md`.

## Actual test results

Automated suite, 26 December 2026:

```text
.\.venv\Scripts\python.exe -m pytest -q
26 passed
```

Live local checks on the same date, with the public tunnel left inactive:

| Check | Result |
|---|---|
| `cloudflared` detection | Not installed |
| `START_AGENT.ps1` | Started localhost gateway on `127.0.0.1:8081`; public tunnel was not started |
| English site `http://127.0.0.1:8080/` | HTTP 200, conference title and University of Al-Maarif present |
| Arabic site `http://127.0.0.1:8080/ar.html` | HTTP 200, Arabic title and جامعة المعارف present |
| Gateway `GET /api/mcp/health` | HTTP 200 |
| Gateway OAuth metadata | Issuer `http://127.0.0.1:8080`, PKCE `S256` |
| Unauthenticated gateway `POST /mcp` | HTTP 401 with `WWW-Authenticate` |
| Authenticated gateway MCP `initialize` | HTTP 200 |
| Authenticated gateway MCP `tools/list` | HTTP 200; `search`, `fetch`, `list_committees`, `mcp_health`, and `request_committee_upsert` present |
| Gateway `/admin`, `/portal`, `/api/admin/audit`, `/api/docs` | HTTP 404 |
| Public HTTPS MCP endpoint | Not activated |
| ChatGPT remote connection | Not tested |

## Security notes

- MCP remains unauthorized without a valid bearer token.
- Write tools still create pending approvals.
- Do not commit `.env`, `data/`, `.cloudflared`, tunnel credentials, or `deploy/cloudflared/config.yml`.
- Do not claim ChatGPT connectivity until a real remote ChatGPT session has completed OAuth and tool discovery.
