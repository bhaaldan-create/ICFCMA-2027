from fastapi.testclient import TestClient


def test_english_site_preserved(client: TestClient):
    response = client.get("/")
    assert response.status_code == 200
    assert "From Application to Impact" in response.text
    assert "University of Al-Maarif" in response.text
    assert "Prof. Dr. Jan Oliver Schwarz" in response.text
    css = client.get("/style.css")
    assert css.status_code == 200
    assert "--navy:#0c3078" in css.text


def test_arabic_site_preserved(client: TestClient):
    response = client.get("/ar.html")
    assert response.status_code == 200
    assert "من التطبيق إلى الأثر" in response.text
    assert "جامعة المعارف" in response.text
    assert "يان أوليفر شفارتس" in response.text


def test_public_committee_api_seeded(client: TestClient):
    response = client.get("/api/public/committees?lang=en")
    assert response.status_code == 200
    names = [m["name"] for m in response.json()["members"]]
    assert "Prof. Dr. Jan Oliver Schwarz" in names
    arabic = client.get("/api/public/committees?lang=ar")
    assert any("شفارتس" in m["name"] for m in arabic.json()["members"])
