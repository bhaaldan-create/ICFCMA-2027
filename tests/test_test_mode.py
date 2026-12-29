from fastapi.testclient import TestClient

from backend.services.test_mode import (
    TEST_RECIPIENT,
    TEST001_SUBJECT,
    build_test001_message,
    enforce_recipient,
    is_enabled,
    load_config,
    prepare_thank_you_preview,
    record_test_send,
    save_config,
)


def test_test_mode_persists_and_blocks_other_recipients(admin_session: TestClient):
    assert is_enabled() is False
    save_config(True, actor="admin@example.com")
    assert is_enabled() is True
    assert load_config()["recipient"] == TEST_RECIPIENT
    enforce_recipient(TEST_RECIPIENT)
    try:
        enforce_recipient("professor@example.com")
        blocked = False
    except ValueError:
        blocked = True
    assert blocked is True
    try:
        enforce_recipient(TEST_RECIPIENT, cc="other@example.com")
        cc_blocked = False
    except ValueError:
        cc_blocked = True
    assert cc_blocked is True
    status = admin_session.get("/api/admin/test-mode")
    assert status.status_code == 200
    payload = status.json()
    assert payload["enabled"] is True
    assert payload["recipient"] == TEST_RECIPIENT
    public = admin_session.get("/api/public/test-mode")
    assert public.status_code == 404
    home = admin_session.get("/")
    arabic = admin_session.get("/ar.html")
    enhance = admin_session.get("/enhance.js")
    assert "TEST MODE" not in home.text
    assert "وضع الاختبار" not in arabic.text
    assert "showTestMode" not in enhance.text
    assert "/api/public/test-mode" not in enhance.text


def test_thank_you_preview_blocked_without_official_template(admin_session: TestClient):
    save_config(True, actor="admin@example.com")
    preview = prepare_thank_you_preview()
    assert preview["blocked"] is True
    assert preview["email_sent"] is False
    assert preview["status"] == "missing_official_template"
    response = admin_session.post("/api/admin/test-mode/prepare-thank-you")
    assert response.status_code == 200
    body = response.json()
    assert body["email_sent"] is False
    assert body["approval_created"] is False
    assert body["blocked"] is True


def test_place_test_only_message_without_sending(admin_session: TestClient):
    save_config(True, actor="admin@example.com")
    response = admin_session.post("/api/admin/test-mode/prepare-test-message")
    assert response.status_code == 200
    body = response.json()
    assert body["email_sent"] is False
    assert body["approval_created"] is False
    assert body["official"] is False
    assert body["test_only"] is True
    assert body["recipient"] == TEST_RECIPIENT
    assert "TEST ONLY" in body["subject"]
    assert "not an official thank-you letter" in body["body"]
    assert "hashema@hu.edu.jo" not in body["body"]
    assert "mhassan@uno.edu" not in body["body"]
    catalog = admin_session.get("/api/admin/test-mode").json()
    assert catalog["preview"]["status"] == "missing_official_template"
    assert catalog["preview"]["test_only_ready"] is True


def test_test001_uses_desktop_thank_you_without_other_recipients(admin_session: TestClient):
    save_config(True, actor="admin@example.com")
    built = build_test001_message()
    assert built["ok"] is True
    assert built["recipient"] == TEST_RECIPIENT
    assert built["subject"] == TEST001_SUBJECT
    assert "Dear Test Researcher" in built["body"]
    assert "Bha.aldan@uoa.edu.iq" in built["body"]
    for marker in ("hashema@hu.edu.jo", "mhassan@uno.edu", "janoliver.schwarz@thi.de", "Al-Shurafat"):
        assert marker not in built["body"]
    preview = admin_session.get("/api/admin/test-mode").json()
    assert preview["test001"]["ok"] is True
    blocked = admin_session.post("/api/admin/test-mode/send-test-001")
    assert blocked.status_code == 200
    body = blocked.json()
    assert body["recipient"] == TEST_RECIPIENT
    assert body["email_sent"] is False
    assert not body.get("gmail_message_id")


def test_test_excel_records_send_without_touching_production(admin_session: TestClient):
    save_config(True, actor="admin@example.com")
    result = record_test_send(
        recipient=TEST_RECIPIENT,
        email_type="thank_you_test",
        sent_at="2026-12-27T04:00:00+00:00",
        delivery_status="sent",
        gmail_message_id="testid001",
        thread_id="thread001",
    )
    assert result["ok"] is True
    row = result["rows"][0]
    assert row["Email"] == TEST_RECIPIENT
    assert row["Reply status"] == "Awaiting Reply"
    assert row["Gmail Message ID"] == "testid001"
