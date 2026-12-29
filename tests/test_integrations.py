from fastapi.testclient import TestClient


def test_unconfigured_integrations_are_honest(admin_session: TestClient):
    overview = admin_session.get("/api/admin/integrations")
    assert overview.status_code == 200
    body = overview.json()
    assert body["gmail"]["configured"] is False
    assert body["scopus"]["status"] == "unconfigured"
    scopus = admin_session.post("/api/admin/integrations/scopus", json={"query": "finance"})
    assert scopus.status_code == 200
    assert scopus.json()["status"] == "unconfigured"
    assert scopus.json()["ok"] is False
    gmail = admin_session.post("/api/admin/integrations/gmail/probe", json={})
    assert gmail.json()["status"] in {"unconfigured", "credentials_missing"}
    assert gmail.json()["configured"] is False
    assert gmail.json().get("email") in {None, ""}
    email = admin_session.post(
        "/api/admin/email",
        json={"to_address": "author@example.com", "subject": "Test", "body": "Hello", "send_now": True},
    )
    assert email.status_code == 200
    assert email.json()["status"] == "queued_unconfigured"


def test_edas_member_export_uses_confirmed_columns(admin_session: TestClient):
    created = admin_session.post(
        "/api/admin/committees",
        json={
            "committee_type": "scientific",
            "name_en": "Eligible Member",
            "email": "eligible@example.com",
            "academic_rank": "Professor",
            "given_name": "Eligible",
            "surname": "Member",
            "affiliation_en": "Example University",
            "country_en": "Iraq",
            "acceptance_status": "confirmed_acceptance",
            "publication_consent": "granted_written",
            "published": False,
        },
    )
    assert created.status_code == 200, created.text
    exported = admin_session.get("/api/admin/integrations/edas/members")
    assert exported.status_code == 200, exported.text
    body = exported.json()
    assert body["columns"] == ["email", "role", "title", "givenname", "surname", "affiliation", "type", "country", "track"]
    assert "eligible@example.com" in body["csv"]
    assert ",member," in body["csv"]
    assert ",academia,IQ," in body["csv"]
    one = admin_session.get(f"/api/admin/integrations/edas/members?member_id={created.json()['id']}")
    assert one.status_code == 200
    assert one.json()["count"] == 1
    assert one.json()["conference_id"] == "36132"


def test_edas_csv_export(admin_session: TestClient):
    exported = admin_session.get("/api/admin/integrations/edas/export")
    assert exported.status_code == 200, exported.text
    assert "title" in exported.json()["csv"]
    assert exported.json()["source"] == "local_database"


def test_correspondence_rejects_missing_outbox(admin_session: TestClient):
    from sqlalchemy.exc import IntegrityError

    from backend.db import get_session_factory
    from backend.models import Correspondence

    db = get_session_factory()()
    db.add(
        Correspondence(
            to_address="author@example.com",
            subject="Integrity check",
            body="Must reference a real outbox row.",
            email_outbox_id=999999,
        )
    )
    raised = False
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raised = True
    finally:
        db.close()
    assert raised is True


def test_inbox_is_honest_when_unconfigured(admin_session: TestClient):
    inbox = admin_session.get("/api/admin/integrations/gmail/inbox")
    assert inbox.status_code == 200
    assert inbox.json()["status"] == "unconfigured"


def test_edas_csv_import(admin_session: TestClient):
    csv_body = "paper,title,abstract,status\n101,Imported EDAS paper,Abstract text,submitted\n"
    response = admin_session.post(
        "/api/admin/integrations/edas/import",
        files={"file": ("edas.csv", csv_body, "text/csv")},
    )
    assert response.status_code == 200, response.text
    assert response.json()["imported"] == 1
    assert "No live EDAS API call was made" in response.json()["note"]


def test_publisher_management(admin_session: TestClient):
    created = admin_session.post(
        "/api/admin/publishers",
        json={
            "name": "Example Publisher",
            "status": "prospect",
            "written_confirmation": False,
            "notes": "Awaiting written confirmation.",
        },
    )
    assert created.status_code == 200
    listed = admin_session.get("/api/admin/publishers")
    names = [p["name"] for p in listed.json()["publishers"]]
    assert "Example Publisher" in names


def test_backup_create(admin_session: TestClient):
    created = admin_session.post("/api/admin/backups", json={})
    assert created.status_code == 200, created.text
    assert created.json()["filename"].endswith(".zip")
    listed = admin_session.get("/api/admin/backups")
    assert listed.json()["backups"]


def test_live_orcid_and_crossref_or_real_error(admin_session: TestClient):
    orcid = admin_session.post("/api/admin/integrations/orcid", json={"orcid": "0000-0002-2995-5308"})
    assert orcid.status_code == 200
    payload = orcid.json()
    assert payload["status"] in {"ok", "error", "not_found"}
    if payload["status"] == "ok":
        assert payload["ok"] is True
        assert payload.get("family_name") or payload.get("given_names")
    crossref = admin_session.post("/api/admin/integrations/crossref", json={"doi": "10.1038/nphys1170"})
    assert crossref.status_code == 200
    cref = crossref.json()
    assert cref["status"] in {"ok", "error", "not_found"}
    if cref["status"] == "ok":
        assert cref["ok"] is True
        assert cref.get("title")
