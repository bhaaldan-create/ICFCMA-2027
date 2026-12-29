# AGENTS.md — ICFCMA 2027

This file coordinates development between Cursor/Grok and ChatGPT (including ChatGPT connected through the local MCP server).

## Project

ICFCMA 2027 is the bilingual conference site and operations platform for:

**From Application to Impact: Managerial and Financial Innovation in the Age of Artificial Intelligence and the Digital Economy**

Host: College of Administrative and Financial Sciences, University of Al-Maarif, Ramadi, Iraq.

## Branch rules

- Work on `development` only.
- Do not modify `main`.
- Do not deploy, publish a public URL, or open university publication until a human approves.
- Do not commit `.env`, `data/`, passwords, SMTP secrets, API keys, or MCP tokens.

## Preserve the public website

Keep the existing Arabic and English pages:

- `index.html` (English)
- `ar.html` (Arabic)
- `style.css`, `logo.png`, `campus.jpg`

The public design, conference text, preview banner, and `noindex` stay in place until the university approves publication. The only public-page additions currently allowed are the portal link and `/enhance.js`, which refreshes the scientific committee from the database and falls back to the static markup if the API is down.

## Runtime

```powershell
.\START_CONFERENCE.bat
.\ICFCMA-2027\START_ICFCMA.bat
```

The master conference workspace is the parent folder `مؤتمر`. Private conference documents stay outside this Git repository.

Local URLs:

- English site: `http://127.0.0.1:8080/`
- Arabic site: `http://127.0.0.1:8080/ar.html`
- Author/reviewer portal: `http://127.0.0.1:8080/portal`
- Administration: `http://127.0.0.1:8080/admin`
- MCP: `http://127.0.0.1:8080/mcp`

On first start, if no administrator exists, credentials are written to `data/bootstrap-admin.txt`. Change that password after login. Never paste those credentials into chat logs or commits.

## Architecture

- FastAPI backend in `backend/`
- SQLite database in `data/icfcma.db`
- Admin UI in `backend/static/admin/`
- Portal UI in `backend/static/portal/`
- MCP server mounted at `/mcp` with bearer-token auth
- Tests in `tests/`

Roles: `admin`, `organizer`, `scientific_chair`, `reviewer`, `author`, `publisher`.

## ChatGPT / MCP

1. Start the local server.
2. Sign in to `/admin` as an administrator.
3. Open **MCP / ChatGPT** and create a client. Copy the access token once.
4. Point a ChatGPT custom MCP connector at the server only after a human approves a reachable HTTPS URL. Until then, keep MCP on localhost.
5. Follow `CHATGPT_CONNECTION_GUIDE.md` for the local connector procedure and `CHATGPT_REMOTE_CONNECTION.md` for the named Cloudflare Tunnel procedure.
6. Do not start public tunnel exposure until `data/tunnel-approval.json` records administrator approval.

Useful MCP tools:

- `search` / `fetch` for ChatGPT lookup
- `list_submissions`, `list_committees`, `list_content`, `update_content`
- `list_publishers`
- `integration_status`
- `lookup_orcid_id`, `lookup_doi`, `search_scopus`
- `ask_local_ollama`
- `list_automation_workflows`, `request_automation_update`, `request_automation_run`, `request_external_actions_authorization`

## Automation Control Center

One in-process scheduler, one persistent task queue, one approval inbox, and one audit log cover five workflow groups: Email and Committees; Manuscripts and Peer Review; Publishers; Website and EDAS; Monitoring, Reports and Backups. Default mode is draft-only. External actions stay blocked until an administrator authorizes them after integration testing.

ChatGPT must treat tool results as the source of truth. If a tool returns `unconfigured`, `unavailable`, or an HTTP error, report that status. Do not invent Scopus hits, Gmail delivery, EDAS sync, publisher confirmation, or plagiarism scores.

## Integration honesty

| Service | Reality |
|---|---|
| Gmail | OAuth 2.0 with `gmail.readonly` and `gmail.send` when a Google client and token exist in `data/`. Legacy SMTP remains a fallback. Otherwise messages stay `queued_unconfigured`. Never report a Gmail SENT id unless Gmail returned it. |
| EDAS | No public REST API. Store conference IDs and import chair CSV exports. |
| Scopus | Requires `SCOPUS_API_KEY`. Without it, return `unconfigured`. |
| ORCID | Public `pub.orcid.org` lookup. Return the live payload or the live error. |
| Crossref | Public `api.crossref.org` lookup. Return the live payload or the live error. |
| Ollama | Local `http://127.0.0.1:11434`. If it is down, return `unavailable`. |
| Similarity | Local shingle/Jaccard against manuscripts in this database. This is not iThenticate or Turnitin. |

## Development workflow

1. Read this file and inspect the current `development` branch.
2. Keep Arabic and English public content aligned.
3. Implement on `development`.
4. Run `.\.venv\Scripts\python.exe -m pytest`.
5. Fix failures.
6. Commit verified work to `development` only when asked, or when the current task explicitly requests a commit.
7. Do not merge to `main` and do not deploy without approval.

## Content rules

- Committee names, ORCID iDs, dates, and publisher statements must match confirmed source material.
- Tracks 4 and 5 remain unpublished until participation and permission are confirmed.
- Acceptance for presentation does not guarantee publication.
- Double-anonymous review: reviewers must not receive author identities through the API.

## Contact

Organizing committee contact on the public site: Dr. Baha Aldan Abdulsattar Faraj, `Bha.aldan@uoa.edu.iq`.
