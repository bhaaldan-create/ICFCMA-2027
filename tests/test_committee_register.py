from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from backend.db import get_session_factory
from backend.models import CommitteeMember, InboundMessage
from backend.services.committee_register import invitation_tracks, refresh_committee_register


def test_inbox_excel_requires_login(client: TestClient):
    assert client.get("/api/admin/inbox/excel").status_code == 401
    assert client.get("/api/admin/inbox/excel/download").status_code == 401


def test_refresh_writes_accepted_and_other_replies(admin_session: TestClient, tmp_path: Path, monkeypatch):
    root = tmp_path / "conference"
    committee_dir = root / "02_اللجان_العلمية"
    committee_dir.mkdir(parents=True)
    (committee_dir / "دعوات اللجنة العلمية - 26-12-2026.md").write_text(
        "\n".join(
            [
                "## Track IV - Integrative",
                "### 62. Ahmad Bayiz Ahmad",
                "**To:** ahmad.bayiz@ukh.edu.krd",
                "scientific committee (Track IV - Integrative).",
                "## Track V - Technical (IEEE)",
                "### 15. Ra'ed Masa'deh",
                "**To:** r.masadeh@ju.edu.jo",
                "scientific committee (Track V - Technical).",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("ICFCMA_CONFERENCE_ROOT", str(root))
    assert invitation_tracks()["ahmad.bayiz@ukh.edu.krd"] == "interdisciplinary"
    db = get_session_factory()()
    try:
        db.add(
            CommitteeMember(
                committee_type="scientific",
                name_en="Prof. Dr. Laith Ali Yousif Al-Hakim",
                email="laith@example.com",
                academic_rank="Professor of Business Management",
                affiliation_en="University of Kufa",
                country_en="Iraq",
                expertise_en="Business Management",
                track="management",
                acceptance_status="confirmed_acceptance",
                publication_consent="granted_written",
                thank_you_status="sent",
                orcid="0000-0003-3066-8709",
                published=True,
            )
        )
        db.add(
            InboundMessage(
                gmail_message_id="decline-1",
                from_email="bedri@example.com",
                from_name="Bedri Tas",
                subject="Re: Invitation to join the scientific committee",
                body_text="I will not be able to join the scientific committee.",
                classification="human_review",
                classification_ar="يحتاج مراجعة بشرية",
                received_at=datetime(2026, 12, 27, tzinfo=timezone.utc),
            )
        )
        db.add(
            InboundMessage(
                gmail_message_id="guest-1",
                from_email="guest@example.com",
                from_name="Guest Editor",
                subject="Re: Invitation to join a guest editor team: forecasting",
                body_text="I do not foresee myself being able to do justice to the SI.",
                classification="human_review",
                classification_ar="يحتاج مراجعة بشرية",
                received_at=datetime(2026, 12, 27, tzinfo=timezone.utc),
            )
        )
        db.add(
            InboundMessage(
                gmail_message_id="ocal-1",
                from_email="nocal@example.com",
                from_name="Nadir Öcal",
                subject="Re: Invitation to the scientific committee: ICFCMA 2027 conference",
                body_text=(
                    "23-12-2026 17:27, BHA ALDAN ABDULSATTAR FARAJ yazmış:\n"
                    "> Members advise on scientific quality and review two to four full papers.\n"
                    "> Would you be willing to join the scientific committee?\n\n"
                    "Dear Aldan,\n\nunfortunately I cannot make any contribution whatsoever."
                ),
                classification="human_review",
                classification_ar="يحتاج مراجعة بشرية",
                received_at=datetime(2026, 12, 25, tzinfo=timezone.utc),
            )
        )
        db.add(
            InboundMessage(
                gmail_message_id="ergun-1",
                from_email="ergun@example.com",
                from_name="Ergun Dogan",
                subject="Re: Greetings from a former student, and an invitation: ICFCMA 2027 conference",
                body_text="Unfortunately, I won’t be able to do that because of time constraints.",
                classification="human_review",
                classification_ar="يحتاج مراجعة بشرية",
                received_at=datetime(2026, 12, 25, tzinfo=timezone.utc),
            )
        )
        db.add(
            InboundMessage(
                gmail_message_id="auto-1",
                from_email="catal@example.com",
                from_name="Cagatay Catal",
                subject="Automatic reply: Invitation to Join the International Scientific Committee – ICFCMA 2027",
                body_text="I am currently out of the office until January 10, 2027.",
                classification="declined_invitation",
                classification_ar="يحتاج مراجعة بشرية",
                received_at=datetime(2026, 12, 27, tzinfo=timezone.utc),
            )
        )
        db.add(
            InboundMessage(
                gmail_message_id="review-1",
                from_email="jawad@example.com",
                from_name="Jawad Syed",
                subject="Re: Invitation to join the scientific committee",
                body_text=(
                    "I will be happy to review two papers.\n\n"
                    "From: BHA ALDAN ABDULSATTAR FARAJ <bha.aldan@uoa.edu.iq>\n"
                    "Dear Professor Jawad Syed, please join the scientific committee."
                ),
                classification="human_review",
                classification_ar="يحتاج مراجعة بشرية",
                received_at=datetime(2026, 12, 26, tzinfo=timezone.utc),
            )
        )
        db.commit()
        result = refresh_committee_register(db, "admin@example.com")
    finally:
        db.close()
    assert result["ok"] is True
    assert result["email_sent"] is False
    assert result["added_accepted"] == 1
    assert result["declined_count"] == 3
    assert result["review_only_count"] == 1
    assert result["other_count"] == 1
    path = Path(result["path"])
    wb = load_workbook(path, data_only=False)
    accepted = wb["الموافقون"]
    emails = [accepted.cell(row, 7).value for row in range(5, accepted.max_row + 1)]
    assert "laith@example.com" in emails
    assert accepted.cell(5, 1).value == '=IF(C5="","",COUNTA(C$5:C5))'
    declined = [wb["اعتذارات"].cell(row, 3).value for row in range(5, wb["اعتذارات"].max_row + 1)]
    review = [wb["تحكيم فقط"].cell(row, 3).value for row in range(5, wb["تحكيم فقط"].max_row + 1)]
    other = [wb["ردود أخرى"].cell(row, 3).value for row in range(5, wb["ردود أخرى"].max_row + 1)]
    assert "bedri@example.com" in declined
    assert "nocal@example.com" in declined
    assert "ergun@example.com" in declined
    assert "guest@example.com" not in declined
    assert "jawad@example.com" in review
    assert "catal@example.com" in other
    wb.close()
    health = admin_session.get("/api/admin/inbox/health").json()
    assert health["accepted_count"] >= 1
    download = admin_session.get("/api/admin/inbox/excel/download")
    assert download.status_code == 200
    assert "spreadsheetml" in download.headers["content-type"]


def test_membership_acceptance_is_not_review_only_when_review_is_also_offered():
    from backend.services.committee_register import classify_other_reply

    row = InboundMessage(
        gmail_message_id="alaidi-accept",
        from_email="alaidi@example.com",
        subject="Re: Invitation to Join the International Scientific Committee – ICFCMA 2027",
        body_text=(
            "I am honored to accept the invitation to join the International Scientific Committee. "
            "I will be available to review research manuscripts during August."
        ),
        classification="human_review",
    )
    assert classify_other_reply(row) == "accepted"
