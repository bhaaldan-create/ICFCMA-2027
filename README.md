# ICFCMA 2027

Bilingual conference website and local operations platform for ICFCMA 2027 at the University of Al-Maarif, Ramadi, Iraq.

## Current public site

- English: `index.html`
- Arabic: `ar.html`

The public pages remain a preview (`noindex`) until the university approves publication.

## Local platform

Double-click `START_ICFCMA.bat` for the unified Windows launcher, or start the backend only:

```powershell
.\start-windows.ps1
```

Stop the unified launcher with `STOP_ICFCMA.bat`. Status, update, and backup helpers are `SYSTEM_STATUS.ps1`, `UPDATE_SYSTEM.ps1`, and `BACKUP_SYSTEM.ps1`.

Then open:

- http://127.0.0.1:8080/
- http://127.0.0.1:8080/ar.html
- http://127.0.0.1:8080/portal
- http://127.0.0.1:8080/admin

The admin dashboard includes the bilingual Automation Control Center. Monitoring and draft-only automation start first. External actions stay blocked until an administrator authorizes them.

Copy `.env.example` to `.env` for local secrets. Do not commit `.env` or `data/`.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest
```

## Branches

Development happens on `development`. Do not modify `main` and do not deploy without approval.

See `AGENTS.md` for ChatGPT/MCP coordination, `CHATGPT_CONNECTION_GUIDE.md` for the local connector procedure, and `CHATGPT_REMOTE_CONNECTION.md` for the gated Cloudflare Tunnel procedure. Public HTTPS exposure stays off until an administrator approves it.
