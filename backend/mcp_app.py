from __future__ import annotations

from pydantic import AnyHttpUrl
from sqlalchemy.orm import Session

from mcp.server import MCPServer
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver.exceptions import ToolError

from backend.audit import audit
from backend.config import get_settings
from backend.db import get_session_factory
from backend.models import (
    ApprovalRequest,
    CommitteeMember,
    ContentBlock,
    Correspondence,
    EdasImport,
    Publisher,
    Submission,
)
from backend.serialize import committee_dict, content_dict, publisher_dict, submission_dict
from backend.services.approvals import approval_dict, correspondence_dict, create_approval
from backend.services.edas import edas_status
from backend.services.gmail import gmail_configured, probe_gmail
from backend.services.oauth import lookup_token
from backend.services.ollama import generate, ollama_status
from backend.services.scholarly import lookup_crossref, lookup_orcid, lookup_scopus


def _db() -> Session:
    return get_session_factory()()


def _actor() -> str:
    token = get_access_token()
    if token is None:
        return "mcp"
    return token.client_id or "mcp"


def _require_scope(*needed: str) -> None:
    token = get_access_token()
    if token is None:
        return
    scopes = set(token.scopes or [])
    if "conference:write" in scopes:
        return
    if any(scope in scopes for scope in needed):
        return
    raise ToolError("This token does not include the required write scope.")


class ConferenceTokenVerifier(TokenVerifier):
    async def verify_token(self, token: str) -> AccessToken | None:
        db = _db()
        try:
            row = lookup_token(db, token)
            if not row:
                return None
            settings = get_settings()
            return AccessToken(
                token=token,
                client_id=row.client_id,
                scopes=row.scopes.split(),
                resource=row.resource or settings.icfcma_mcp_resource_url,
            )
        finally:
            db.close()


def build_mcp() -> MCPServer:
    settings = get_settings()
    mcp = MCPServer(
        "ICFCMA-2027",
        instructions=(
            "Conference operations server for ICFCMA 2027. "
            "Never invent integration results. If a service is unconfigured or a live call fails, report that status. "
            "Write operations create pending administrative approvals and do not change published records until an administrator approves them. "
            "Do not expose passwords, SMTP secrets, API keys, or unpublished reviewer identities."
        ),
        token_verifier=ConferenceTokenVerifier(),
        auth=AuthSettings(
            issuer_url=AnyHttpUrl(settings.icfcma_public_base_url),
            resource_server_url=AnyHttpUrl(settings.icfcma_mcp_resource_url),
            required_scopes=["conference:read"],
            scopes_supported=[
                "conference:read",
                "conference:write",
                "committees:write",
                "cms:write",
                "email:write",
                "approvals:read",
            ],
            validate_token_resource=False,
        ),
    )

    @mcp.tool()
    def search(query: str) -> dict:
        """Search conference submissions, committee members, and content by keyword."""
        db = _db()
        try:
            q = f"%{query}%"
            submissions = db.query(Submission).filter(Submission.title.ilike(q)).limit(10).all()
            members = (
                db.query(CommitteeMember)
                .filter(
                    (CommitteeMember.name_en.ilike(q))
                    | (CommitteeMember.name_ar.ilike(q))
                    | (CommitteeMember.email.ilike(q))
                    | (CommitteeMember.orcid.ilike(q))
                )
                .limit(10)
                .all()
            )
            blocks = db.query(ContentBlock).filter(ContentBlock.title.ilike(q)).limit(10).all()
            results = (
                [{"id": f"submission:{s.id}", "title": s.title, "type": "submission"} for s in submissions]
                + [{"id": f"committee:{m.id}", "title": m.name_en, "type": "committee"} for m in members]
                + [{"id": f"content:{b.id}", "title": b.title or b.key, "type": "content"} for b in blocks]
            )
            audit(db, _actor(), "mcp_search", query[:200])
            return {"results": results}
        finally:
            db.close()

    @mcp.tool()
    def fetch(id: str) -> dict:
        """Fetch a search result by id, for example submission:1 or committee:2."""
        db = _db()
        try:
            kind, _, raw = id.partition(":")
            if kind == "submission":
                row = db.get(Submission, int(raw))
                if not row:
                    return {"error": "not_found"}
                return {"id": id, "title": row.title, "text": row.abstract, "metadata": submission_dict(row, hide_authors=True)}
            if kind == "committee":
                row = db.get(CommitteeMember, int(raw))
                if not row:
                    return {"error": "not_found"}
                return {"id": id, "title": row.name_en, "text": row.expertise_en, "metadata": committee_dict(row)}
            if kind == "content":
                row = db.get(ContentBlock, int(raw))
                if not row:
                    return {"error": "not_found"}
                return {"id": id, "title": row.title, "text": row.body, "metadata": content_dict(row)}
            return {"error": "unknown_id"}
        finally:
            db.close()

    @mcp.tool()
    def list_submissions() -> dict:
        """List manuscript submissions and their current status."""
        db = _db()
        try:
            rows = db.query(Submission).order_by(Submission.id.desc()).limit(100).all()
            return {"submissions": [submission_dict(r, hide_authors=True) for r in rows]}
        finally:
            db.close()

    @mcp.tool()
    def list_committees(committee_type: str = "all") -> dict:
        """List committee members. Use scientific, organizing, or all."""
        db = _db()
        try:
            query = db.query(CommitteeMember)
            if committee_type in {"scientific", "organizing"}:
                query = query.filter_by(committee_type=committee_type)
            rows = query.order_by(CommitteeMember.committee_type, CommitteeMember.sort_order, CommitteeMember.id).all()
            return {"count": len(rows), "members": [committee_dict(r) for r in rows]}
        finally:
            db.close()

    @mcp.tool()
    def request_committee_upsert(
        name_en: str,
        committee_type: str = "scientific",
        track: str = "",
        name_ar: str = "",
        affiliation_en: str = "",
        affiliation_ar: str = "",
        country_en: str = "",
        country_ar: str = "",
        expertise_en: str = "",
        expertise_ar: str = "",
        orcid: str = "",
        email: str = "",
        academic_rank: str = "",
        acceptance_status: str = "",
        acceptance_evidence: str = "",
        publication_consent: str = "",
        participation_role: str = "",
        reviewer_capacity: int | None = None,
        member_id: int = 0,
        published: bool = True,
    ) -> dict:
        """Request a committee create or update. An administrator must approve it before the public record changes."""
        _require_scope("committees:write")
        db = _db()
        try:
            from backend.services.committee_acceptance import detect_duplicate

            payload = {
                "id": member_id or None,
                "committee_type": committee_type,
                "track": track,
                "name_en": name_en,
                "name_ar": name_ar,
                "affiliation_en": affiliation_en,
                "affiliation_ar": affiliation_ar,
                "country_en": country_en,
                "country_ar": country_ar,
                "expertise_en": expertise_en,
                "expertise_ar": expertise_ar,
                "orcid": orcid,
                "email": email,
                "academic_rank": academic_rank,
                "acceptance_status": acceptance_status,
                "acceptance_evidence": acceptance_evidence,
                "publication_consent": publication_consent,
                "participation_role": participation_role,
                "reviewer_capacity": reviewer_capacity,
                "published": published,
                "sort_order": 100,
            }
            duplicate = detect_duplicate(db, payload)
            row = create_approval(db, "committee_upsert", payload, _actor())
            return {"approval": approval_dict(row), "applied": False, "duplicate": duplicate}
        finally:
            db.close()

    @mcp.tool()
    def request_committee_delete(member_id: int) -> dict:
        """Request deletion of a committee member. Requires administrative approval."""
        _require_scope("committees:write")
        db = _db()
        try:
            row = create_approval(db, "committee_delete", {"id": member_id}, _actor())
            return {"approval": approval_dict(row), "applied": False}
        finally:
            db.close()

    @mcp.tool()
    def list_content(lang: str = "en") -> dict:
        """List CMS content blocks for English or Arabic."""
        db = _db()
        try:
            rows = db.query(ContentBlock).filter_by(lang=lang).all()
            return {"blocks": [content_dict(r) for r in rows]}
        finally:
            db.close()

    @mcp.tool()
    def request_content_update(key: str, lang: str, title: str, body: str, published: bool = True) -> dict:
        """Request a bilingual CMS change. Requires administrative approval before publication."""
        _require_scope("cms:write")
        db = _db()
        try:
            row = create_approval(
                db,
                "content_upsert",
                {"key": key, "lang": lang, "title": title, "body": body, "published": published},
                _actor(),
            )
            return {"approval": approval_dict(row), "applied": False}
        finally:
            db.close()

    @mcp.tool()
    def list_publishers() -> dict:
        """List publisher records. Publication is unconfirmed until written confirmation is stored."""
        db = _db()
        try:
            return {"publishers": [publisher_dict(p) for p in db.query(Publisher).all()]}
        finally:
            db.close()

    @mcp.tool()
    def list_correspondence(status: str = "") -> dict:
        """List stored conference correspondence and delivery status."""
        db = _db()
        try:
            query = db.query(Correspondence)
            if status:
                query = query.filter_by(status=status)
            rows = query.order_by(Correspondence.id.desc()).limit(100).all()
            return {"messages": [correspondence_dict(r) for r in rows]}
        finally:
            db.close()

    @mcp.tool()
    def prepare_thank_you_email(member_email: str) -> dict:
        """Prepare a thank-you draft for a verified committee member. Does not send email."""
        _require_scope("email:write")
        db = _db()
        try:
            from backend.services.committee_acceptance import prepare_thank_you

            row = db.query(CommitteeMember).filter(CommitteeMember.email.ilike(member_email)).first()
            if not row:
                return {"error": "not_found"}
            return prepare_thank_you(db, row)
        finally:
            db.close()

    @mcp.tool()
    def request_email(to_address: str, subject: str, body: str, submission_id: int = 0, send_now: bool = False) -> dict:
        """Queue a Gmail correspondence request. Sending still requires administrative approval and configured SMTP."""
        _require_scope("email:write")
        db = _db()
        try:
            row = create_approval(
                db,
                "email_send",
                {
                    "to_address": to_address,
                    "subject": subject,
                    "body": body,
                    "submission_id": submission_id or None,
                    "kind": "general",
                    "send_now": send_now,
                },
                _actor(),
            )
            return {
                "approval": approval_dict(row),
                "applied": False,
                "gmail_configured": gmail_configured(),
            }
        finally:
            db.close()

    @mcp.tool()
    def request_acceptance_tracking(
        submission_id: int,
        status: str,
        decision_note: str = "",
        notify: bool = False,
        to_address: str = "",
        send_now: bool = False,
    ) -> dict:
        """Request an acceptance or decision update, optionally with a notification email. Requires approval."""
        _require_scope("conference:write", "email:write")
        db = _db()
        try:
            row = create_approval(
                db,
                "acceptance_track",
                {
                    "submission_id": submission_id,
                    "status": status,
                    "decision_note": decision_note,
                    "notify": notify,
                    "to_address": to_address,
                    "send_now": send_now,
                },
                _actor(),
            )
            return {"approval": approval_dict(row), "applied": False}
        finally:
            db.close()

    @mcp.tool()
    def list_approvals(status: str = "pending") -> dict:
        """List administrative approval requests created by ChatGPT or other MCP clients."""
        db = _db()
        try:
            q = db.query(ApprovalRequest)
            if status:
                q = q.filter_by(status=status)
            rows = q.order_by(ApprovalRequest.id.desc()).limit(100).all()
            return {"approvals": [approval_dict(r) for r in rows]}
        finally:
            db.close()

    @mcp.tool()
    def edas_integration_status(export_members: bool = False, member_email: str = "") -> dict:
        """Report EDAS infrastructure status. EDAS has no public REST API; this does not claim a live sync."""
        db = _db()
        try:
            from backend.models import CommitteeMember
            from backend.services.edas import export_edas_members

            imports = db.query(EdasImport).order_by(EdasImport.id.desc()).limit(20).all()
            payload = {
                "edas": edas_status(db),
                "imports": [
                    {
                        "id": row.id,
                        "filename": row.filename,
                        "rows_imported": row.rows_imported,
                        "notes": row.notes,
                    }
                    for row in imports
                ],
            }
            if export_members:
                member_id = None
                if member_email:
                    row = db.query(CommitteeMember).filter(CommitteeMember.email.ilike(member_email)).first()
                    member_id = row.id if row else -1
                payload["member_export"] = export_edas_members(db, member_id)
            return payload
        finally:
            db.close()

    @mcp.tool()
    def integration_status() -> dict:
        """Report live integration configuration and local Ollama availability. Does not invent results."""
        db = _db()
        try:
            settings = get_settings()
            return {
                "gmail": probe_gmail(db),
                "edas": edas_status(db),
                "scopus": {"configured": bool(settings.scopus_api_key)},
                "orcid": {"configured": True, "mode": "public_api"},
                "crossref": {"configured": True, "mode": "public_api"},
                "ollama": ollama_status(db),
            }
        finally:
            db.close()

    @mcp.tool()
    def lookup_orcid_id(orcid: str) -> dict:
        """Look up a public ORCID record. Returns the live API result or the actual error."""
        db = _db()
        try:
            return lookup_orcid(orcid, db)
        finally:
            db.close()

    @mcp.tool()
    def lookup_doi(doi: str) -> dict:
        """Look up a DOI in Crossref. Returns the live API result or the actual error."""
        db = _db()
        try:
            return lookup_crossref(doi, db)
        finally:
            db.close()

    @mcp.tool()
    def search_scopus(query: str) -> dict:
        """Search Scopus if an API key is configured. Otherwise returns unconfigured without fabricating hits."""
        db = _db()
        try:
            return lookup_scopus(query, db)
        finally:
            db.close()

    @mcp.tool()
    def ask_local_ollama(prompt: str) -> dict:
        """Ask the local Ollama model. Returns unavailable if Ollama cannot be reached."""
        return generate(prompt, "You assist ICFCMA 2027. Do not invent unpublished facts.")

    @mcp.tool()
    def list_automation_workflows() -> dict:
        """List the five automation workflows, queue, and recent execution history."""
        db = _db()
        try:
            from backend.services.automation import control_center_state

            return control_center_state(db)
        finally:
            db.close()

    @mcp.tool()
    def request_automation_update(
        key: str,
        enabled: bool | None = None,
        mode: str = "",
        interval_minutes: int = -1,
    ) -> dict:
        """Request a workflow change. The change stays pending until an administrator approves it."""
        _require_scope("conference:write")
        db = _db()
        try:
            payload = {"key": key}
            if enabled is not None:
                payload["enabled"] = enabled
            if mode:
                payload["mode"] = mode
            if interval_minutes >= 0:
                payload["interval_minutes"] = interval_minutes
            row = create_approval(db, "automation_workflow", payload, _actor())
            return {"approval": approval_dict(row), "applied": False}
        finally:
            db.close()

    @mcp.tool()
    def request_automation_run(key: str) -> dict:
        """Run a workflow now in draft or monitoring mode. External sends still require administrator authorization."""
        _require_scope("conference:write")
        db = _db()
        try:
            from backend.services.automation import run_dict, run_now

            return run_dict(run_now(db, key, _actor()))
        finally:
            db.close()

    @mcp.tool()
    def request_external_actions_authorization(authorized: bool = True) -> dict:
        """Request administrator authorization before any external automation action can run."""
        _require_scope("conference:write")
        db = _db()
        try:
            row = create_approval(db, "automation_external", {"authorized": authorized}, _actor())
            return {"approval": approval_dict(row), "applied": False}
        finally:
            db.close()

    @mcp.tool()
    def mcp_health() -> dict:
        """Check MCP database connectivity and integration honesty flags."""
        db = _db()
        try:
            members = db.query(CommitteeMember).count()
            pending = db.query(ApprovalRequest).filter_by(status="pending").count()
            audit(db, _actor(), "mcp_health", "ok")
            return {
                "ok": True,
                "database": "ok",
                "committee_members": members,
                "pending_approvals": pending,
                "gmail_configured": gmail_configured(),
                "transport": "streamable-http",
            }
        finally:
            db.close()

    return mcp
