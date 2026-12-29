from fastapi.testclient import TestClient


def test_public_pages_load_cms_enhancer(client: TestClient):
    english = client.get("/")
    arabic = client.get("/ar.html")
    enhance = client.get("/enhance.js")
    assert english.status_code == 200
    assert arabic.status_code == 200
    assert "/enhance.js" in english.text
    assert "/enhance.js" in arabic.text
    assert 'name="robots" content="noindex"' in english.text
    assert 'name="robots" content="noindex"' in arabic.text
    assert "Preview version" in english.text
    assert "نسخة للمعاينة" in arabic.text
    assert enhance.status_code == 200
    assert "/api/public/content?lang=" in enhance.text
    assert "hero_title" in enhance.text
    assert "contact_email" in enhance.text


def test_site_content_fields_are_seeded(admin_session: TestClient):
    public_ar = admin_session.get("/api/public/content?lang=ar").json()["blocks"]
    public_en = admin_session.get("/api/public/content?lang=en").json()["blocks"]
    for key in ("hero_title", "hero_lead", "about_p1", "submission_status", "contact_email", "venue_p1"):
        assert public_ar[key]["body"]
        assert public_en[key]["body"]
    admin = admin_session.get("/api/admin/content").json()["blocks"]
    keys = {(row["key"], row["lang"]) for row in admin}
    assert ("hero_title", "ar") in keys
    assert ("contact_name", "en") in keys


def test_saved_cms_text_is_published_for_the_site(admin_session: TestClient):
    saved = admin_session.post(
        "/api/admin/content",
        json={
            "key": "submission_status",
            "lang": "ar",
            "title": "حالة التقديم",
            "body": "نص حالة تجريبي للمعاينة",
            "published": True,
        },
    )
    assert saved.status_code == 200
    public = admin_session.get("/api/public/content?lang=ar").json()["blocks"]
    assert public["submission_status"]["body"] == "نص حالة تجريبي للمعاينة"
    hidden = admin_session.post(
        "/api/admin/content",
        json={
            "key": "submission_status",
            "lang": "ar",
            "title": "حالة التقديم",
            "body": "نص مخفي",
            "published": False,
        },
    )
    assert hidden.status_code == 200
    public_hidden = admin_session.get("/api/public/content?lang=ar").json()["blocks"]
    assert "submission_status" not in public_hidden


def test_admin_content_editor_is_bilingual(client: TestClient):
    page = client.get("/admin")
    script = client.get("/static/admin/admin.js")
    dictionary = client.get("/static/i18n.js")
    assert page.status_code == 200
    assert "admin.js?v=27" in page.text
    assert "placeTestMessage" in dictionary.text
    assert "saveMember" in script.text
    assert "committeesIntro" in dictionary.text
    assert "SITE_CONTENT_FIELDS" in script.text
    assert "cmsHeroTitle" in dictionary.text
    assert "عنوان المؤتمر" in dictionary.text
    assert "معاينة الموقع العربي" in dictionary.text
