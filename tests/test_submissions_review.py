from io import BytesIO

from fastapi.testclient import TestClient


ABSTRACT = " ".join(["research"] * 220)


def _login(client: TestClient, email: str, password: str) -> str:
    response = client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    csrf = response.json()["csrf"]
    client.headers.update({"X-CSRF-Token": csrf})
    return csrf


def test_submission_review_integrity_flow(admin_session: TestClient):
    created_reviewer = admin_session.post(
        "/api/admin/users",
        json={
            "email": "reviewer@example.com",
            "password": "ReviewerPass123!",
            "full_name": "Reviewer One",
            "role": "reviewer",
        },
    )
    assert created_reviewer.status_code == 200
    reviewer_id = created_reviewer.json()["id"]

    admin_session.post("/api/auth/logout", json={})
    register = admin_session.post(
        "/api/auth/register",
        json={"email": "author2@example.com", "password": "AuthorPass123!", "full_name": "Author Two"},
    )
    assert register.status_code == 200
    admin_session.headers.update({"X-CSRF-Token": register.json()["csrf"]})

    submission = admin_session.post(
        "/api/submissions",
        json={
            "title": "Institutional foresight under digital uncertainty",
            "abstract": ABSTRACT,
            "keywords": "foresight, finance",
            "track": "management",
            "authors": [{"full_name": "Author Two", "email": "author2@example.com", "is_corresponding": True}],
        },
    )
    assert submission.status_code == 200, submission.text
    submission_id = submission.json()["id"]
    upload = admin_session.post(
        f"/api/submissions/{submission_id}/files",
        files={"manuscript": ("paper.txt", BytesIO(b"Original manuscript text about foresight and finance."), "text/plain")},
    )
    assert upload.status_code == 200, upload.text
    finalized = admin_session.post(f"/api/submissions/{submission_id}/submit", json={})
    assert finalized.status_code == 200, finalized.text
    assert finalized.json()["integrity"]["method"] == "local_shingle_jaccard"

    admin_session.post("/api/auth/logout", json={})
    _login(admin_session, "admin@example.com", "AdminPass123!")
    assigned = admin_session.post(
        "/api/reviews/assign",
        json={"submission_id": submission_id, "reviewer_id": reviewer_id},
    )
    assert assigned.status_code == 200, assigned.text
    review_id = assigned.json()["id"]

    admin_session.post("/api/auth/logout", json={})
    _login(admin_session, "reviewer@example.com", "ReviewerPass123!")
    reviewed = admin_session.post(
        f"/api/reviews/{review_id}",
        json={
            "originality": 4,
            "methodology": 4,
            "relevance": 5,
            "clarity": 4,
            "ethics": 5,
            "recommendation": "accept",
            "comments_authors": "Clear contribution.",
            "comments_chairs": "Suitable for the management track.",
        },
    )
    assert reviewed.status_code == 200, reviewed.text

    admin_session.post("/api/auth/logout", json={})
    _login(admin_session, "admin@example.com", "AdminPass123!")
    decision = admin_session.post(
        f"/api/submissions/{submission_id}/decision",
        json={"status": "accepted", "decision_note": "Accepted for presentation."},
    )
    assert decision.status_code == 200
    assert decision.json()["status"] == "accepted"


def test_abstract_length_enforced(admin_session: TestClient):
    response = admin_session.post(
        "/api/submissions",
        json={"title": "Too short", "abstract": "short abstract", "authors": []},
    )
    assert response.status_code == 400
    missing = admin_session.post(
        "/api/submissions",
        json={"title": "Missing abstract", "authors": []},
    )
    assert missing.status_code == 400
    empty = admin_session.post(
        "/api/submissions",
        json={"title": "Empty abstract", "abstract": "   ", "authors": []},
    )
    assert empty.status_code == 400
