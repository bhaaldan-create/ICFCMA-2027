from fastapi.testclient import TestClient

from backend.db import get_session_factory
from backend.models import CommitteeMember
from backend.services.committee_acceptance import detect_duplicate, run_acceptance_workflow


def test_acceptance_workflow_uses_verified_record_and_prevents_duplicates(admin_session: TestClient):
    db = get_session_factory()()
    try:
        member = db.query(CommitteeMember).filter_by(name_en="Prof. Dr. Jan Oliver Schwarz").one()
        member.email = "janoliver.schwarz@thi.de"
        member.acceptance_status = "confirmed_acceptance"
        member.acceptance_evidence = "Verified register acceptance for workflow test"
        member.publication_consent = "granted_written"
        member.thank_you_status = "unknown"
        member.published = True
        db.commit()
        first = run_acceptance_workflow(db, "pytest", "janoliver.schwarz@thi.de")
        second = run_acceptance_workflow(db, "pytest", "janoliver.schwarz@thi.de")
        count = db.query(CommitteeMember).filter_by(email="janoliver.schwarz@thi.de").count()
        duplicate = detect_duplicate(db, {"email": "janoliver.schwarz@thi.de", "name_en": "Prof. Dr. Jan Oliver Schwarz"})
    finally:
        db.close()
    assert first["external_action"] == "not_taken"
    assert first["email_sent"] is False
    assert first["live_edas_upload"] is False
    assert first["processed"][0]["created"] is False
    assert first["processed"][0]["duplicate_prevented"] is True
    assert first["processed"][0]["thank_you"] == "missing_official_template"
    assert second["processed"][0]["thank_you"] == "missing_official_template"
    assert count == 1
    assert duplicate["duplicate"] is True
    public = admin_session.get("/api/public/committees?lang=en")
    names = [row["name"] for row in public.json()["members"]]
    assert "Prof. Dr. Jan Oliver Schwarz" in names


def test_mcp_lists_acceptance_tools(admin_session: TestClient):
    created = admin_session.post("/api/admin/mcp/clients", json={"name": "ChatGPT"})
    token = created.json()["access_token"]
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }
    listed = admin_session.post(
        "/mcp",
        headers=headers,
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
    )
    assert listed.status_code == 200, listed.text
    for name in [
        "mcp_health",
        "list_committees",
        "search",
        "fetch",
        "request_committee_upsert",
        "list_correspondence",
        "prepare_thank_you_email",
        "list_approvals",
        "edas_integration_status",
        "list_automation_workflows",
    ]:
        assert name in listed.text
