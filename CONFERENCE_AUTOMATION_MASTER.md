# ICFCMA 2027 — Conference Automation Master

Branch: `development` only. No public publication. No automatic external correspondence.

## Current phase

**Phase A — Gmail, official templates, Excel synchronization, notifications, and TEST MODE.**

Phases B–H are not started. Phase 2 requires administrator approval.

## Phase A status

| Item | Status |
|---|---|
| Existing architecture reused | PASS |
| Live Gmail OAuth (`bha.aldan@uoa.edu.iq`) | PASS |
| Battal historical send audit, not resent | PASS |
| Official English thank-you template | BLOCKED — only a draft file exists |
| Production Excel committee register | PASS read; TEST MODE uses a separate workbook |
| Incoming conference mail monitor | Implemented; purity repairs in Phase A |
| TEST MODE restricted to `taefcalls@gmail.com` | Implemented; indicator stays inside administration only |
| Test-only thank-you message | Placed for review; not an official template; not sent |
| Phase 1 live send | BLOCKED until the administrator approves the test-only preview. Official template remains missing. |

## Rules retained

- Do not invent official templates, professor data, or ORCID iDs.
- Do not send test messages to real professors.
- Do not modify production committee records during TEST MODE.
- Do not proceed to Phase B without administrator approval.

## Next required human action

Review the TEST ONLY message in administration, then approve sending that test message to `taefcalls@gmail.com` only. Official thank-you letters still require an approved official template.
