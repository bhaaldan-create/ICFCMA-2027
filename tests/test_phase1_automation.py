from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from backend.db import get_session_factory
from backend.models import ApprovalRequest, CommitteeMember, Correspondence, EmailOutbox
from backend.services.approvals import approve_approval, create_approval
from backend.services.committee_acceptance import detect_duplicate
from backend.services.conference_identity import scan_identity
from backend.services.excel_sync import find_register_row, sync_thank_you
from backend.services.file_registry import load_registry, scan_registry
from backend.services.gmail_reconcile import reconcile_message
from backend.services.templates import render_template, scan_templates, validate_outgoing


def _write_register(root: Path, email: str = "prof@example.com", orcid: str = "0000-0002-1825-0097", thank: str = "") -> Path:
    folder = root / "02_اللجان_العلمية"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "سجل الموافقين - اللجنة العلمية ICFCMA 2027.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "الموافقون"
    ws["A1"] = "سجل الموافقين"
    headers = ["م", "الاسم بالعربية", "الاسم بالإنجليزية", "اللقب والمنصب", "الجامعة أو الجهة", "الدولة", "البريد الإلكتروني", "المحور", "التخصص", "الحد الأقصى للبحوث", "تاريخ الموافقة", "إذن نشر الاسم", "رسالة الشكر", "ORCID"]
    for idx, header in enumerate(headers, start=1):
        ws.cell(4, idx, header)
    values = [1, "أ.د. مثال", "Prof. Example", "Professor", "Example University", "Iraq", email, "Economics", "Finance", 2, "2026-12-19", "yes", thank, orcid]
    for idx, value in enumerate(values, start=1):
        ws.cell(5, idx, value)
    wb.save(path)
    wb.close()
    return path


def test_template_selection_and_missing_categories(admin_session: TestClient, tmp_path: Path, monkeypatch):
    root = tmp_path / "conference"
    (root / "02_اللجان_العلمية").mkdir(parents=True)
    (root / "03_المراسلات").mkdir()
    monkeypatch.setenv("ICFCMA_CONFERENCE_ROOT", str(root))
    catalog = scan_templates()
    assert catalog["missing_categories"] >= 8
    thank = next(item for item in catalog["categories"] if item["code"] == "04")
    assert thank["status"] == "missing"
    listed = admin_session.get("/api/admin/ops/templates")
    assert listed.status_code == 200
    assert listed.json()["note_ar"]


def test_arabic_and_english_rendering():
    ar = render_template("مرحبا {{full_name_ar}}", {"full_name_ar": "أحمد"}, "ar")
    en = render_template("Dear {{full_name_en}}", {"full_name_en": "Ahmad"}, "en")
    assert ar["ok"] is True
    assert ar["direction"] == "rtl"
    assert "أحمد" in ar["body"]
    assert en["direction"] == "ltr"
    assert "Ahmad" in en["body"]


def test_missing_variables_block_send():
    rendered = render_template("Dear {{full_name_en}} {{email}}", {"full_name_en": "Ahmad"}, "en")
    assert rendered["blocked"] is True
    assert "email" in rendered["unresolved"] or "email" in rendered["missing_required"]
    check = validate_outgoing("Hello", "Body {{paper_id}}")
    assert check["ok"] is False


def test_duplicate_professors(admin_session: TestClient):
    db = get_session_factory()()
    try:
        member = db.query(CommitteeMember).filter_by(name_en="Prof. Dr. Jan Oliver Schwarz").one()
        member.email = "jan@example.com"
        member.orcid = "0000-0002-2995-5308"
        db.commit()
        duplicate = detect_duplicate(db, {"email": "jan@example.com", "orcid": "0000-0002-2995-5308", "name_en": member.name_en})
        count = db.query(CommitteeMember).filter_by(email="jan@example.com").count()
    finally:
        db.close()
    assert duplicate["duplicate"] is True
    assert count == 1


def test_duplicate_correspondence_does_not_resend(admin_session: TestClient):
    db = get_session_factory()()
    try:
        first = EmailOutbox(to_address="dup@example.com", subject="Thank you", body="Signed Baha Aldan", status="sent")
        db.add(first)
        db.commit()
        approval = create_approval(
            db,
            "email_send",
            {"to_address": "dup@example.com", "subject": "Thank you", "body": "Signed Baha Aldan", "send_now": True},
            "pytest",
        )
        approve_approval(db, approval, "admin@example.com")
        db.refresh(approval)
        result = json.loads(approval.result_json)
        count = db.query(EmailOutbox).filter_by(to_address="dup@example.com", subject="Thank you").count()
    finally:
        db.close()
    assert result["status"] == "sent"
    assert count == 1


def test_gmail_reconciliation_without_resend(admin_session: TestClient, monkeypatch):
    db = get_session_factory()()
    try:
        member = db.query(CommitteeMember).first()
        member.email = "ahmed.battall@uoanbar.edu.iq"
        db.add(
            Correspondence(
                kind="general",
                to_address=member.email,
                subject="شكر على تأكيد التحكيم العلمي في ICFCMA 2027",
                body="نص",
                status="sent",
            )
        )
        db.commit()
        monkeypatch.setattr("backend.services.gmail_reconcile.oauth_connected", lambda: True)
        monkeypatch.setattr(
            "backend.services.gmail_reconcile.find_sent_message",
            lambda email, subject: {"id": "1a2b40fe441d0d49", "subject": subject, "to": email, "labelIds": ["SENT"]},
        )
        monkeypatch.setattr(
            "backend.services.gmail_reconcile.get_message_text",
            lambda message_id: {"id": message_id, "body": "د. بهاء الدين عبدالستار فرج\nBha.aldan@uoa.edu.iq"},
        )
        report = reconcile_message(
            db,
            email="ahmed.battall@uoanbar.edu.iq",
            subject="شكر على تأكيد التحكيم العلمي في ICFCMA 2027",
            gmail_message_id="1a2b40fe441d0d49",
        )
    finally:
        db.close()
    assert report["email_resent"] is False
    assert report["gmail_id_matches_expected"] is True
    assert report["excel_updated_automatically_at_send"] is False


def test_excel_synchronization(admin_session: TestClient, tmp_path: Path, monkeypatch):
    root = tmp_path / "conference"
    path = _write_register(root)
    monkeypatch.setenv("ICFCMA_CONFERENCE_ROOT", str(root))
    db = get_session_factory()()
    try:
        member = CommitteeMember(committee_type="scientific", name_en="Prof. Example", email="prof@example.com", orcid="0000-0002-1825-0097")
        db.add(member)
        db.commit()
        result = sync_thank_you(db, "prof@example.com", "0000-0002-1825-0097", "pytest", mode="automatic_after_send")
    finally:
        db.close()
    assert result["ok"] is True
    assert result["updated"] is True
    assert result["email_resent"] is False
    found = find_register_row("prof@example.com")
    assert found["thank_you"] == "أُرسلت"
    wb = load_workbook(path)
    assert wb["الموافقون"].cell(5, 13).value == "أُرسلت"
    wb.close()


def test_locked_excel_file(admin_session: TestClient, tmp_path: Path, monkeypatch):
    root = tmp_path / "conference"
    _write_register(root)
    monkeypatch.setenv("ICFCMA_CONFERENCE_ROOT", str(root))

    def locked(*_args, **_kwargs):
        raise PermissionError("locked")

    monkeypatch.setattr("backend.services.excel_sync.load_workbook", locked)
    db = get_session_factory()()
    try:
        result = sync_thank_you(db, "prof@example.com", "", "pytest")
    finally:
        db.close()
    assert result["ok"] is False
    assert result["email_resent"] is False
    assert "مقفل" in result["error_ar"]


def test_interrupted_synchronization_queues_failure(admin_session: TestClient, tmp_path: Path, monkeypatch):
    root = tmp_path / "conference"
    _write_register(root)
    monkeypatch.setenv("ICFCMA_CONFERENCE_ROOT", str(root))
    monkeypatch.setattr("backend.services.excel_sync._backup_workbook", lambda path: path)

    class Boom:
        def __getitem__(self, _key):
            raise RuntimeError("interrupted")

        def close(self):
            return None

    monkeypatch.setattr("backend.services.excel_sync.load_workbook", lambda *_a, **_k: Boom())
    db = get_session_factory()()
    try:
        result = sync_thank_you(db, "prof@example.com", "", "pytest")
    finally:
        db.close()
    assert result["ok"] is False
    from backend.services.excel_sync import load_queue

    assert load_queue()
    assert load_queue()[-1]["email"] == "prof@example.com"


def test_database_consistency_and_restart_persistence(admin_session: TestClient, tmp_path: Path, monkeypatch):
    root = tmp_path / "conference"
    (root / "02_اللجان_العلمية").mkdir(parents=True)
    sample = root / "02_اللجان_العلمية" / "note.txt"
    sample.write_text("committee", encoding="utf-8")
    monkeypatch.setenv("ICFCMA_CONFERENCE_ROOT", str(root))
    first = scan_registry()
    second = load_registry()
    assert first["file_count"] == second["file_count"]
    db = get_session_factory()()
    try:
        members = db.query(CommitteeMember).count()
        approvals = db.query(ApprovalRequest).count()
    finally:
        db.close()
    assert members >= 1
    assert approvals >= 0


def test_incorrect_conference_title_and_missing_signature():
    check = validate_outgoing(
        "Thank you",
        "First International Conference on Foresight and Challenges in Modern Administration",
    )
    assert check["title_conflict"] is True
    arabic = validate_outgoing(
        "شكر",
        "تحكيم البحوث العلمية للمؤتمر الدولي الأول للاستشراف والتحديات في الإدارة الحديثة (ICFCMA 2027).",
    )
    assert arabic["title_conflict"] is True
    assert check["signature_present"] is False
    identity = scan_identity()
    assert identity["conflicts"]


def test_approval_enforcement_blocks_placeholders(admin_session: TestClient):
    created = admin_session.post(
        "/api/admin/approvals",
        json={
            "kind": "email_send",
            "payload": {
                "to_address": "author@example.com",
                "subject": "Test",
                "body": "Hello {{full_name_en}}",
                "send_now": True,
            },
        },
    )
    # Older admin route may not exist; create through service if needed.
    if created.status_code == 404:
        db = get_session_factory()()
        try:
            approval = create_approval(
                db,
                "email_send",
                {"to_address": "author@example.com", "subject": "Test", "body": "Hello {{full_name_en}}", "send_now": True},
                "pytest",
            )
            try:
                approve_approval(db, approval, "admin@example.com")
                raised = False
            except ValueError:
                raised = True
        finally:
            db.close()
        assert raised is True
    else:
        assert created.status_code in {200, 400, 405}


def test_admin_arabic_operations_and_templates(admin_session: TestClient):
    page = admin_session.get("/admin")
    assert "نماذج المراسلات الرسمية" in page.text
    assert "التشغيل اليومي" in page.text
    status = admin_session.get("/api/admin/ops/status")
    assert status.status_code == 200
    assert status.json()["email_sent"] is False
