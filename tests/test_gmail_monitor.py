from datetime import datetime, timezone

from fastapi.testclient import TestClient

from backend.db import get_session_factory
from backend.models import CommitteeMember, InboundMessage
from backend.services.gmail_monitor import record_inbound, sync_once
from backend.services.mail_classify import classify_rules, parse_from, proposed_updates


def test_parse_from_and_rule_classification():
    name, email = parse_from('د. احمد حسين بتال <ahmed.battall@uoanbar.edu.iq>')
    assert email == "ahmed.battall@uoanbar.edu.iq"
    assert "بتال" in name
    assert classify_rules("Re: دعوة", "أوافق على عضوية اللجنة العلمية") == "committee_acceptance"
    assert classify_rules("Review", "I accept to serve as a reviewer") == "reviewer_acceptance"
    assert classify_rules("إذن نشر", "أوافق على نشر الاسم") == "publication_permission"
    assert classify_rules("اعتذار", "أعتذر ولن أتمكن من المشاركة") == "declined_invitation"
    assert classify_rules("Mail delivery failed", "Delivery Status Notification") == "delivery_failure"
    assert classify_rules("hello", "random unrelated text") == "human_review"


def test_proposed_updates_do_not_invent_affiliation():
    updates = proposed_updates("committee_acceptance", "أوافق على العضوية", {"participation_role": "scientific"})
    assert updates["acceptance_status"] == "confirmed_acceptance"
    assert "affiliation_en" not in updates


def test_inbound_match_and_duplicate_prevention(admin_session: TestClient):
    db = get_session_factory()()
    try:
        member = db.query(CommitteeMember).filter(CommitteeMember.name_en == "Prof. Ahmad Hussein Battal").first()
        assert member is not None
        member.email = "ahmed.battall@uoanbar.edu.iq"
        db.commit()
        db.refresh(member)
        message = {
            "id": "gmail-test-1",
            "threadId": "t1",
            "from": f"{member.name_en} <{member.email}>",
            "subject": "ICFCMA 2027 committee reply",
            "body": "أوافق على عضوية اللجنة العلمية",
            "snippet": "أوافق",
            "labelIds": ["INBOX"],
            "received_at": datetime.now(timezone.utc),
        }
        first = record_inbound(db, message, notify=False)
        second = record_inbound(db, message, notify=False)
        assert first is not None
        assert second.id == first.id
        assert first.member_id == member.id
        assert first.from_email == member.email.lower()
        assert db.query(InboundMessage).filter_by(gmail_message_id="gmail-test-1").count() == 1
        unrelated = record_inbound(
            db,
            {
                "id": "gmail-test-2",
                "from": "News <news@example.com>",
                "subject": "Weekly digest",
                "body": "Sale this weekend",
                "labelIds": ["INBOX"],
            },
            notify=False,
        )
        assert unrelated is None
    finally:
        db.close()


def test_inbox_requires_login(client: TestClient):
    assert client.get("/api/admin/inbox/health").status_code == 401
    assert client.get("/api/admin/inbox/messages").status_code == 401


def test_inbox_dashboard_and_health(admin_session: TestClient):
    health = admin_session.get("/api/admin/inbox/health")
    assert health.status_code == 200
    payload = health.json()
    assert payload["check_seconds"] == 120
    assert payload["email_sent"] is False
    messages = admin_session.get("/api/admin/inbox/messages")
    assert messages.status_code == 200
    page = admin_session.get("/admin")
    assert "صندوق وارد المؤتمر" in page.text
    assert "notify-bell" in page.text


def test_sync_without_gmail_reports_arabic_error(admin_session: TestClient, monkeypatch):
    monkeypatch.setattr("backend.services.gmail_monitor.oauth_connected", lambda: False)
    db = get_session_factory()()
    try:
        result = sync_once(db, force=True, notify=False)
    finally:
        db.close()
    assert result["gmail_connected"] is False
    assert "Gmail" in (result.get("error_ar") or "")
    assert result["email_sent"] is False


def test_history_sync_records_only_new_conference_mail(admin_session: TestClient, monkeypatch):
    db = get_session_factory()()
    try:
        member = db.query(CommitteeMember).filter(CommitteeMember.name_en == "Prof. Ahmad Hussein Battal").first()
        member.email = "ahmed.battall@uoanbar.edu.iq"
        db.commit()
        email = member.email
    finally:
        db.close()

    monkeypatch.setattr("backend.services.gmail_monitor.oauth_connected", lambda: True)
    monkeypatch.setattr("backend.services.gmail_monitor.current_history_id", lambda: "200")
    monkeypatch.setattr(
        "backend.services.gmail_monitor.list_history",
        lambda start, page="": {
            "status_code": 200,
            "payload": {
                "historyId": "201",
                "history": [{"messagesAdded": [{"message": {"id": "hist-1"}}]}],
            },
        },
    )
    monkeypatch.setattr(
        "backend.services.gmail_monitor.get_monitor_message",
        lambda message_id: {
            "id": message_id,
            "threadId": "th",
            "from": f"Professor <{email}>",
            "subject": "ICFCMA 2027",
            "body": "أحتاج معلومات إضافية عن الدعوة",
            "snippet": "أحتاج معلومات",
            "labelIds": ["INBOX"],
            "received_at": datetime.now(timezone.utc),
        },
    )
    db = get_session_factory()()
    try:
        from backend.services.gmail_monitor import get_state

        state = get_state(db)
        state.history_id = "100"
        state.backfill_version = 4
        db.commit()
        first = sync_once(db, force=True, notify=False)
        second = sync_once(db, force=True, notify=False)
        count = db.query(InboundMessage).filter_by(gmail_message_id="hist-1").count()
    finally:
        db.close()
    assert first["email_sent"] is False
    assert second["email_sent"] is False
    assert count == 1
    listed = admin_session.get("/api/admin/inbox/messages").json()["messages"]
    assert any(item["gmail_message_id"] == "hist-1" for item in listed)
    notes = admin_session.get("/api/admin/inbox/notifications").json()
    assert notes["unread"] >= 1


def test_history_sync_skips_missing_gmail_messages(admin_session: TestClient, monkeypatch):
    monkeypatch.setattr("backend.services.gmail_monitor.oauth_connected", lambda: True)
    monkeypatch.setattr("backend.services.gmail_monitor.current_history_id", lambda: "300")
    monkeypatch.setattr(
        "backend.services.gmail_monitor.list_history",
        lambda start, page="": {
            "status_code": 200,
            "payload": {
                "historyId": "301",
                "history": [
                    {"messagesAdded": [{"message": {"id": "gone-1"}}]},
                    {"messagesAdded": [{"message": {"id": "hist-keep"}}]},
                ],
            },
        },
    )

    def fake_message(message_id: str):
        if message_id == "gone-1":
            raise ValueError("Gmail API request failed: HTTP 404")
        return {
            "id": message_id,
            "threadId": "th-keep",
            "from": "Professor <keep@example.com>",
            "subject": "Re: Invitation to join the scientific committee and review papers: 2027 international conference",
            "body": "I accept the invitation.",
            "snippet": "I accept",
            "labelIds": ["INBOX"],
            "received_at": datetime.now(timezone.utc),
        }

    monkeypatch.setattr("backend.services.gmail_monitor.get_monitor_message", fake_message)
    db = get_session_factory()()
    try:
        from backend.services.gmail_monitor import get_state

        state = get_state(db)
        state.history_id = "299"
        state.backfill_version = 4
        db.commit()
        result = sync_once(db, force=True, notify=False)
        kept = db.query(InboundMessage).filter_by(gmail_message_id="hist-keep").count()
        missing = db.query(InboundMessage).filter_by(gmail_message_id="gone-1").count()
        history_id = get_state(db).history_id
    finally:
        db.close()
    assert result["email_sent"] is False
    assert result["monitoring_status"] in {"ok", "disabled"}
    assert kept == 1
    assert missing == 0
    assert history_id == "301"


def test_drafts_and_scientific_committee_filter(admin_session: TestClient):
    db = get_session_factory()()
    try:
        draft = record_inbound(
            db,
            {
                "id": "gmail-draft-1",
                "from": "Organizer <bha.aldan@uoa.edu.iq>",
                "subject": "ICFCMA 2027 – Invitation to cooperate on selected management papers",
                "body": "Draft invitation",
                "labelIds": ["DRAFT"],
            },
            notify=False,
        )
        committee = record_inbound(
            db,
            {
                "id": "gmail-committee-1",
                "from": "Raihan Taqui Syed <rtsyed@uaeu.ac.ae>",
                "subject": "Re: Invitation to join the scientific committee and review papers: 2027 international conference, University of Al-Maarif",
                "body": "I accept the invitation.",
                "labelIds": ["INBOX"],
            },
            notify=False,
        )
        unrelated = record_inbound(
            db,
            {
                "id": "gmail-campus-1",
                "from": "Campus <deputy.office@uoa.edu.iq>",
                "subject": "تذكير بموعد الندوة العلمية اليوم",
                "body": "ندوة داخلية لجامعة المعارف",
                "labelIds": ["INBOX"],
            },
            notify=False,
        )
        other_cfp = record_inbound(
            db,
            {
                "id": "gmail-other-cfp",
                "from": "ICABEP <icabep@tiu.edu.iq>",
                "subject": "Call for Papers: 7th ICABEP 2025 (Hybrid Mode)",
                "body": "Please contact the scientific committee of ICABEP 2025.",
                "labelIds": ["INBOX"],
            },
            notify=False,
        )
        classification = committee.classification if committee is not None else ""
    finally:
        db.close()
    assert draft is None
    assert committee is not None
    assert unrelated is None
    assert other_cfp is None
    assert classification in {"committee_acceptance", "human_review"}


def test_committee_sender_unrelated_mail_is_not_recorded(admin_session: TestClient):
    db = get_session_factory()()
    try:
        member = db.query(CommitteeMember).filter(CommitteeMember.name_en == "Prof. Ahmad Hussein Battal").first()
        member.email = "ahmed.battall@uoanbar.edu.iq"
        db.commit()
        unrelated = record_inbound(
            db,
            {
                "id": "gmail-daset-1",
                "from": "Prof. Ahmad Hussein Battal <ahmed.battall@uoanbar.edu.iq>",
                "subject": "Re: [DASET'26] #1571226612 has been uploaded",
                "body": "Thank you for informing me. DASET conference upload.",
                "labelIds": ["INBOX"],
            },
            notify=False,
        )
        related = record_inbound(
            db,
            {
                "id": "gmail-committee-keep",
                "from": "Prof. Ahmad Hussein Battal <ahmed.battall@uoanbar.edu.iq>",
                "subject": "Re: Invitation to join the scientific committee and review papers: 2027 international conference, University of Al-Maarif",
                "body": "أوافق على عضوية اللجنة العلمية",
                "labelIds": ["INBOX"],
            },
            notify=False,
        )
    finally:
        db.close()
    assert unrelated is None
    assert related is not None
