import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient

from backend.config import get_settings


def test_gmail_oauth_status_shows_wizard_without_credentials(admin_session: TestClient):
    status = admin_session.get("/api/admin/integrations/gmail/status")
    assert status.status_code == 200, status.text
    body = status.json()
    assert body["configured"] is False
    assert body["connected"] is False
    assert body["status"] == "credentials_missing"
    assert body.get("email") in {None, ""}
    wizard = body["wizard"]
    assert wizard["redirect_uri"] == "http://127.0.0.1:8080/oauth/gmail/callback"
    assert "https://www.googleapis.com/auth/gmail.readonly" in wizard["scopes"]
    assert "https://www.googleapis.com/auth/gmail.send" in wizard["scopes"]
    assert len(wizard["scopes"]) == 2
    urls = [item["url"] for item in wizard["links"]]
    assert "https://console.cloud.google.com/" in urls
    assert "https://console.cloud.google.com/apis/library/gmail.googleapis.com" in urls
    connect = admin_session.post("/api/admin/integrations/gmail/connect", json={})
    assert connect.status_code == 200
    assert connect.json()["ready"] is False
    assert connect.json()["status"] == "credentials_missing"
    assert "authorization_url" not in connect.json()


def test_saving_client_does_not_claim_connection(admin_session: TestClient):
    saved = admin_session.post(
        "/api/admin/integrations/gmail/client",
        json={"client_id": "example-client-id.apps.googleusercontent.com", "client_secret": "example-client-secret"},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["connected"] is False
    assert saved.json()["status"] == "authorization_required"
    assert "example-client-secret" not in saved.text
    data_dir = get_settings().data_dir
    secret_file = Path(data_dir) / "gmail-oauth-client.json"
    assert secret_file.exists()
    raw = secret_file.read_bytes()
    assert b"example-client-secret" not in raw
    status = admin_session.get("/api/admin/integrations/gmail/status").json()
    assert status["connected"] is False
    assert status["status"] == "authorization_required"
    assert status.get("email") in {None, ""}
    connect = admin_session.post("/api/admin/integrations/gmail/connect", json={})
    assert connect.status_code == 200
    payload = connect.json()
    assert payload["ready"] is True
    url = payload["authorization_url"]
    assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    assert "gmail.readonly" in url
    assert "gmail.send" in url
    assert "gmail.modify" not in url
    assert "https://mail.google.com/" not in url
    token_file = Path(data_dir) / "gmail-oauth-token.json"
    assert token_file.exists() is False
    pending = Path(data_dir) / "gmail-oauth-pending.json"
    assert pending.exists()
    assert b"example-client-secret" not in pending.read_bytes()
    state = parse_qs(urlparse(url).query)["state"][0]
    admin_session.cookies.delete("icfcma_gmail_oauth")
    callback = admin_session.get(f"/oauth/gmail/callback?code=fake&state={state}", follow_redirects=False)
    assert callback.status_code == 303
    assert "invalid_state" not in callback.headers["location"]
    assert Path(data_dir).joinpath("gmail-oauth-token.json").exists() is False


def test_callback_rejects_invalid_state_and_does_not_store_tokens(admin_session: TestClient):
    response = admin_session.get("/oauth/gmail/callback?code=fake&state=fake", follow_redirects=False)
    assert response.status_code == 303
    assert "gmail=error" in response.headers["location"]
    token_file = Path(get_settings().data_dir) / "gmail-oauth-token.json"
    assert token_file.exists() is False
    status = admin_session.get("/api/admin/integrations/gmail/status").json()
    assert status["connected"] is False
    assert status.get("last_oauth", {}).get("error") == "invalid_state"
    assert status.get("last_oauth", {}).get("error_ar")


def test_json_import_stores_encrypted_client_without_connecting(admin_session: TestClient):
    payload = {
        "web": {
            "client_id": "example-client-id.apps.googleusercontent.com",
            "client_secret": "example-client-secret",
            "redirect_uris": ["http://127.0.0.1:8080/oauth/gmail/callback"],
            "project_id": "example-project",
        }
    }
    imported = admin_session.post(
        "/api/admin/integrations/gmail/client-json",
        files={"file": ("client.json", json.dumps(payload), "application/json")},
    )
    assert imported.status_code == 200, imported.text
    assert imported.json()["connected"] is False
    assert "example-client-secret" not in imported.text
    raw = Path(get_settings().data_dir).joinpath("gmail-oauth-client.json").read_bytes()
    assert b"example-client-secret" not in raw
    status = admin_session.get("/api/admin/integrations/gmail/status").json()
    assert status["connected"] is False
    assert status["status"] == "authorization_required"


def test_html_only_gmail_body_is_decoded():
    import base64

    from backend.services.gmail_oauth import _decode_body

    html = "<html><body>Unfortunately, I won’t be able to do that because of time constraints.</body></html>"
    payload = {
        "mimeType": "multipart/alternative",
        "parts": [
            {
                "mimeType": "text/html",
                "body": {"data": base64.urlsafe_b64encode(html.encode("utf-8")).decode("ascii")},
            }
        ],
    }
    text = _decode_body(payload)
    assert "won't be able to do that" in text.replace("’", "'")
    assert "<html>" not in text


def test_disconnect_and_unconfigured_send_stay_honest(admin_session: TestClient):
    disconnected = admin_session.post("/api/admin/integrations/gmail/disconnect", json={})
    assert disconnected.status_code == 200
    assert disconnected.json()["connected"] is False
    email = admin_session.post(
        "/api/admin/email",
        json={"to_address": "author@example.com", "subject": "Test", "body": "Hello", "send_now": True},
    )
    assert email.json()["status"] == "queued_unconfigured"
