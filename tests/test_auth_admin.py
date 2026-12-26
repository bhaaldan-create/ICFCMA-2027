from fastapi.testclient import TestClient


def test_login_and_dashboard(admin_session: TestClient):
    me = admin_session.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["user"]["role"] == "admin"
    dash = admin_session.get("/api/admin/dashboard")
    assert dash.status_code == 200
    assert dash.json()["committee_members"] >= 9


def test_rejects_bad_password(client: TestClient):
    response = client.post("/api/auth/login", json={"email": "admin@example.com", "password": "wrong-password"})
    assert response.status_code == 401


def test_author_cannot_open_admin_users(client: TestClient):
    register = client.post(
        "/api/auth/register",
        json={"email": "author@example.com", "password": "AuthorPass123!", "full_name": "Author"},
    )
    assert register.status_code == 200
    denied = client.get("/api/admin/users")
    assert denied.status_code == 403


def test_cms_bilingual_update(admin_session: TestClient):
    saved = admin_session.post(
        "/api/admin/content",
        json={"key": "notice", "lang": "ar", "title": "تنبيه", "body": "نص تجريبي", "published": True},
    )
    assert saved.status_code == 200
    public = admin_session.get("/api/public/content?lang=ar")
    assert public.json()["blocks"]["notice"]["body"] == "نص تجريبي"


def test_committee_management(admin_session: TestClient):
    created = admin_session.post(
        "/api/admin/committees",
        json={
            "committee_type": "organizing",
            "name_en": "Test Organizer",
            "name_ar": "منظم تجريبي",
            "published": True,
            "sort_order": 50,
        },
    )
    assert created.status_code == 200
    listed = admin_session.get("/api/admin/committees?committee_type=organizing")
    names = [m["name_en"] for m in listed.json()["members"]]
    assert "Test Organizer" in names
    again = admin_session.post(
        "/api/admin/committees",
        json={
            "committee_type": "organizing",
            "name_en": "Test Organizer",
            "name_ar": "منظم تجريبي",
            "published": True,
            "sort_order": 50,
        },
    )
    assert again.status_code == 200
    assert again.json()["duplicate_prevented"] is True
    listed = admin_session.get("/api/admin/committees?committee_type=organizing")
    assert [m["name_en"] for m in listed.json()["members"]].count("Test Organizer") == 1
