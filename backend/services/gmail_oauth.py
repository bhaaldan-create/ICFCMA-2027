from __future__ import annotations

import base64
import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken

from itsdangerous import BadSignature, URLSafeTimedSerializer

from backend.config import get_settings

GMAIL_READONLY = "https://www.googleapis.com/auth/gmail.readonly"
GMAIL_SEND = "https://www.googleapis.com/auth/gmail.send"
GMAIL_SCOPES = (GMAIL_READONLY, GMAIL_SEND)
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
PROFILE_URL = "https://gmail.googleapis.com/gmail/v1/users/me/profile"
SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
LIST_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
HISTORY_URL = "https://gmail.googleapis.com/gmail/v1/users/me/history"
STATE_COOKIE = "icfcma_gmail_oauth"


def redirect_uri() -> str:
    return get_settings().icfcma_public_base_url.rstrip("/") + "/oauth/gmail/callback"


def _fernet() -> Fernet:
    digest = hashlib.sha256(get_settings().secret_key.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def _client_path() -> Path:
    return get_settings().data_dir / "gmail-oauth-client.json"


def _token_path() -> Path:
    return get_settings().data_dir / "gmail-oauth-token.json"


def _pending_path() -> Path:
    return get_settings().data_dir / "gmail-oauth-pending.json"


def _last_path() -> Path:
    return get_settings().data_dir / "gmail-oauth-last.json"


def _probe_path() -> Path:
    return get_settings().data_dir / "gmail-oauth-probe.json"


def _write_secret(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = _fernet().encrypt(json.dumps(payload).encode("utf-8"))
    path.write_bytes(raw)


def _read_secret(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        raw = _fernet().decrypt(path.read_bytes())
    except (InvalidToken, ValueError, OSError):
        return None
    try:
        payload = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


def client_configured() -> bool:
    return load_client() is not None


def import_client_json(payload: dict) -> dict:
    block = payload.get("web") or payload.get("installed") or payload
    if not isinstance(block, dict):
        raise ValueError("OAuth JSON does not contain a client object")
    client_id = str(block.get("client_id") or "").strip()
    client_secret = str(block.get("client_secret") or "").strip()
    if not client_id.endswith(".apps.googleusercontent.com") or len(client_secret) < 8:
        raise ValueError("OAuth JSON is missing a complete client ID or client secret")
    redirects = [str(item) for item in (block.get("redirect_uris") or [])]
    expected = redirect_uri()
    if redirects and expected not in redirects:
        raise ValueError("OAuth JSON redirect URI does not match " + expected)
    save_client(client_id, client_secret)
    return {
        "saved": True,
        "client_configured": True,
        "redirect_ok": (not redirects) or expected in redirects,
        "project_id": block.get("project_id") or payload.get("project_id") or "",
    }


def save_client(client_id: str, client_secret: str) -> None:
    _write_secret(
        _client_path(),
        {"client_id": client_id.strip(), "client_secret": client_secret.strip()},
    )


def load_client() -> dict | None:
    row = _read_secret(_client_path())
    if row and row.get("client_id") and row.get("client_secret"):
        return row
    settings = get_settings()
    client_id = (settings.gmail_oauth_client_id or "").strip()
    client_secret = (settings.gmail_oauth_client_secret or "").strip()
    if client_id and client_secret:
        return {"client_id": client_id, "client_secret": client_secret}
    return None


def masked_client_id() -> str:
    client = load_client()
    if not client:
        return ""
    value = client["client_id"]
    if len(value) <= 12:
        return value[:4] + "…"
    return value[:8] + "…" + value[-6:]


def _state_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_settings().secret_key, salt="icfcma-gmail-oauth")


def dump_oauth_state(state: str, code_verifier: str) -> str:
    return _state_serializer().dumps({"state": state, "code_verifier": code_verifier})


def load_oauth_state(token: str, max_age: int = 600) -> dict | None:
    try:
        payload = _state_serializer().loads(token, max_age=max_age)
    except BadSignature:
        return None
    if not isinstance(payload, dict) or not payload.get("state") or not payload.get("code_verifier"):
        return None
    return payload


def save_pending_state(state: str, code_verifier: str) -> None:
    _write_secret(
        _pending_path(),
        {
            "state": state,
            "code_verifier": code_verifier,
            "created_at": datetime.now(timezone.utc).isoformat(),
        },
    )


def load_pending_state(state: str, max_age_seconds: int = 600) -> dict | None:
    payload = _read_secret(_pending_path())
    if not payload or payload.get("state") != state or not payload.get("code_verifier"):
        return None
    created = payload.get("created_at") or ""
    try:
        started = datetime.fromisoformat(created)
    except ValueError:
        return None
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) - started > timedelta(seconds=max_age_seconds):
        return None
    return payload


def clear_pending_state() -> None:
    path = _pending_path()
    if path.exists():
        path.unlink()


def record_oauth_event(status: str, detail: str, error: str = "") -> None:
    _write_secret(
        _last_path(),
        {
            "status": status,
            "detail": detail[:500],
            "error": error[:120],
            "at": datetime.now(timezone.utc).isoformat(),
        },
    )


def last_oauth_event() -> dict | None:
    return _read_secret(_last_path())


def save_last_probe(payload: dict) -> None:
    safe = {
        "status": payload.get("status"),
        "email": payload.get("email"),
        "scopes": payload.get("scopes") or [],
        "inbox_status": payload.get("inbox_status"),
        "inbox_count": payload.get("inbox_count"),
        "inbox_preview": payload.get("inbox_preview") or [],
        "send_status": payload.get("send_status"),
        "sent_status": payload.get("sent_status"),
        "sent_count": payload.get("sent_count"),
        "refresh_status": payload.get("refresh_status"),
        "detail": str(payload.get("detail") or "")[:300],
        "at": datetime.now(timezone.utc).isoformat(),
    }
    _write_secret(_probe_path(), safe)


def last_probe() -> dict | None:
    return _read_secret(_probe_path())


def explain_oauth_error(error: str, detail: str = "") -> dict:
    key = (error or detail or "").strip()
    mapping = {
        "invalid_state": {
            "error_ar": "حالة المصادقة غير صالحة أو انتهت صلاحيتها.",
            "solution_ar": "افتح لوحة الإدارة فقط عبر http://127.0.0.1:8080/admin ثم اضغط ربط حساب Gmail مرة أخرى. لا تستخدم localhost.",
        },
        "access_denied": {
            "error_ar": "رفض Google التفويض أو ألغى المستخدم شاشة الموافقة.",
            "solution_ar": "أعد الربط ووافق على صلاحيتي قراءة Gmail وإرسال الرسائل. إذا ظهرت رسالة Access blocked فأضف الحساب كمستخدم تجريبي في شاشة موافقة OAuth.",
        },
        "admin_policy_enforced": {
            "error_ar": "سياسة Google Workspace تمنع هذا التطبيق من الوصول إلى Gmail.",
            "solution_ar": "اطلب من مسؤول Google Workspace في الجامعة تعليم تطبيق OAuth كموثوق لنطاقي gmail.readonly و gmail.send من Security → API controls.",
        },
        "redirect_uri_mismatch": {
            "error_ar": "عنوان إعادة التوجيه غير مطابق لما هو مسجّل في Google Cloud.",
            "solution_ar": "أضف حرفياً http://127.0.0.1:8080/oauth/gmail/callback في عميل OAuth من نوع Web application.",
        },
        "invalid_client": {
            "error_ar": "معرّف العميل أو سر العميل غير مقبول لدى Google.",
            "solution_ar": "انسخ Client ID و Client secret الحاليين من Google Cloud ثم احفظهما من جديد في لوحة التكامل.",
        },
        "org_internal": {
            "error_ar": "تطبيق OAuth مضبوط على Internal، والحساب المستخدم خارج المؤسسة.",
            "solution_ar": "إما استخدم حساباً من نفس مؤسسة Google Workspace، أو غيّر نوع المستخدم إلى External وأضف الحسابات كمستخدمين تجريبيين.",
        },
        "no_callback": {
            "error_ar": "بدأت المصادقة ولم يعد Google إلى التطبيق.",
            "solution_ar": "تأكد أن نطاقي gmail.readonly و gmail.send محفوظان في Data Access، وأن الجمهور Internal، ثم أعد الربط من http://127.0.0.1:8080/admin بحساب الجامعة. إذا ظهرت شاشة كلمة مرور أو تحقق بخطوتين فأكملها يدوياً.",
        },
    }
    if "did not grant the required Gmail" in (detail or ""):
        return {
            "error_ar": "Google لم يمنح صلاحيتي قراءة Gmail وإرسال الرسائل.",
            "solution_ar": "في شاشة موافقة Google حدّد النطاقين gmail.readonly و gmail.send ثم أعد الربط.",
        }
    if "refresh token" in (detail or "").lower():
        return {
            "error_ar": "Google لم يُرجع رمز تحديث.",
            "solution_ar": "من حساب Google احذف صلاحية التطبيق ثم اضغط إعادة المصادقة ووافق من جديد.",
        }
    if "token exchange failed" in (detail or "").lower() or "invalid_grant" in key:
        return {
            "error_ar": "فشل تبادل رمز التفويض مع Google.",
            "solution_ar": "تأكد من سر العميل الحالي ومن عنوان إعادة التوجيه ثم أعد الربط فوراً قبل انتهاء صلاحية الرمز.",
        }
    chosen = mapping.get(key) or mapping.get(detail)
    if chosen:
        return chosen
    return {
        "error_ar": detail or error or "فشل ربط Gmail.",
        "solution_ar": "راجع سجل التدقيق، ثم أعد الربط من http://127.0.0.1:8080/admin بعد التحقق من مستخدمي الاختبار وسياسة Workspace.",
    }


def token_record() -> dict | None:
    return _read_secret(_token_path())


def clear_tokens() -> None:
    path = _token_path()
    if path.exists():
        path.unlink()


def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    return verifier, challenge


def begin_authorization() -> dict:
    client = load_client()
    if not client:
        return {"ready": False, "wizard": setup_wizard()}
    verifier, challenge = _pkce()
    state = secrets.token_urlsafe(24)
    params = {
        "client_id": client["client_id"],
        "redirect_uri": redirect_uri(),
        "response_type": "code",
        "scope": " ".join(GMAIL_SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "false",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "hd": "uoa.edu.iq",
        "login_hint": "bha.aldan@uoa.edu.iq",
    }
    return {
        "ready": True,
        "authorization_url": AUTH_URL + "?" + urlencode(params),
        "state": state,
        "code_verifier": verifier,
        "redirect_uri": redirect_uri(),
        "scopes": list(GMAIL_SCOPES),
    }


def exchange_code(code: str, code_verifier: str) -> dict:
    client = load_client()
    if not client:
        raise ValueError("Google OAuth client credentials are missing")
    response = httpx.post(
        TOKEN_URL,
        data={
            "client_id": client["client_id"],
            "client_secret": client["client_secret"],
            "code": code,
            "code_verifier": code_verifier,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri(),
        },
        timeout=30,
    )
    if response.status_code != 200:
        payload = {}
        try:
            payload = response.json()
        except Exception:
            payload = {}
        error = str(payload.get("error") or "")
        description = str(payload.get("error_description") or "")
        detail = f"Google token exchange failed: HTTP {response.status_code}"
        if error:
            detail += f" {error}"
        if description:
            detail += f" ({description})"
        raise ValueError(detail)
    token = response.json()
    scopes = [item for item in str(token.get("scope") or "").split() if item]
    missing = [scope for scope in GMAIL_SCOPES if scope not in scopes]
    if missing:
        raise ValueError("Google did not grant the required Gmail read and send scopes")
    if not token.get("refresh_token"):
        raise ValueError("Google did not return a refresh token")
    expires = datetime.now(timezone.utc) + timedelta(seconds=int(token.get("expires_in") or 3600))
    record = {
        "access_token": token["access_token"],
        "refresh_token": token["refresh_token"],
        "expires_at": expires.isoformat(),
        "scopes": scopes,
        "email": "",
    }
    profile = gmail_profile(record["access_token"])
    record["email"] = profile.get("emailAddress") or ""
    _write_secret(_token_path(), record)
    return {"email": record["email"], "scopes": scopes}


def _refresh(record: dict) -> dict:
    client = load_client()
    if not client or not record.get("refresh_token"):
        raise ValueError("Gmail OAuth is not connected")
    response = httpx.post(
        TOKEN_URL,
        data={
            "client_id": client["client_id"],
            "client_secret": client["client_secret"],
            "refresh_token": record["refresh_token"],
            "grant_type": "refresh_token",
        },
        timeout=30,
    )
    if response.status_code != 200:
        raise ValueError(f"Google token refresh failed: HTTP {response.status_code}")
    token = response.json()
    expires = datetime.now(timezone.utc) + timedelta(seconds=int(token.get("expires_in") or 3600))
    record["access_token"] = token["access_token"]
    record["expires_at"] = expires.isoformat()
    if token.get("scope"):
        record["scopes"] = [item for item in str(token["scope"]).split() if item]
    _write_secret(_token_path(), record)
    return record


def access_token() -> str | None:
    record = token_record()
    if not record or not record.get("refresh_token"):
        return None
    expires = record.get("expires_at") or ""
    try:
        expiry = datetime.fromisoformat(expires)
    except ValueError:
        expiry = datetime.now(timezone.utc)
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)
    if expiry <= datetime.now(timezone.utc) + timedelta(seconds=60):
        record = _refresh(record)
    return record.get("access_token") or None


def oauth_connected() -> bool:
    record = token_record()
    return bool(record and record.get("refresh_token") and record.get("email"))


def connected_email() -> str:
    record = token_record() or {}
    return str(record.get("email") or "")


def gmail_profile(token: str) -> dict:
    response = httpx.get(PROFILE_URL, headers={"Authorization": f"Bearer {token}"}, timeout=30)
    if response.status_code != 200:
        raise ValueError(f"Gmail profile request failed: HTTP {response.status_code}")
    return response.json()


def probe_oauth() -> dict:
    if not client_configured():
        return {
            "configured": False,
            "connected": False,
            "status": "credentials_missing",
            "email": None,
            "detail": "Google OAuth client credentials are not stored.",
            "wizard": setup_wizard(),
        }
    if not oauth_connected():
        return {
            "configured": False,
            "connected": False,
            "status": "authorization_required",
            "email": None,
            "detail": "Google client credentials are stored. Gmail authorization has not been completed.",
            "redirect_uri": redirect_uri(),
        }
    try:
        token = access_token()
        if not token:
            raise ValueError("Gmail access token is unavailable")
        profile = gmail_profile(token)
        email = profile.get("emailAddress") or connected_email()
        record = token_record() or {}
        record["email"] = email
        _write_secret(_token_path(), record)
        inbox = list_messages("in:inbox", limit=5)
        sent = list_messages("in:sent", limit=5)
        refreshed = _refresh(token_record() or record)
        return {
            "configured": True,
            "connected": True,
            "status": "connected",
            "email": email,
            "detail": "Gmail profile request succeeded.",
            "scopes": refreshed.get("scopes") or record.get("scopes") or list(GMAIL_SCOPES),
            "inbox_status": "ok",
            "inbox_count": len(inbox),
            "inbox_preview": [{"id": item.get("id"), "subject": item.get("subject"), "from": item.get("from")} for item in inbox],
            "send_status": "granted" if GMAIL_SEND in (refreshed.get("scopes") or record.get("scopes") or []) else "missing",
            "sent_status": "ok",
            "sent_count": len(sent),
            "refresh_status": "ok" if refreshed.get("access_token") else "error",
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "configured": False,
            "connected": False,
            "status": "error",
            "email": connected_email() or None,
            "detail": str(exc),
        }


def disconnect() -> None:
    record = token_record() or {}
    token = record.get("refresh_token") or record.get("access_token")
    clear_tokens()
    if token:
        try:
            httpx.post(REVOKE_URL, data={"token": token}, timeout=20)
        except Exception:
            return


def _api_get(path: str, params: list[tuple[str, str]] | dict | None = None) -> dict:
    token = access_token()
    if not token:
        raise ValueError("Gmail is not connected")
    response = httpx.get(path, params=params or {}, headers={"Authorization": f"Bearer {token}"}, timeout=30)
    if response.status_code != 200:
        raise ValueError(f"Gmail API request failed: HTTP {response.status_code}")
    return response.json()


def _message_detail(message_id: str) -> dict:
    detail = _api_get(
        f"{LIST_URL}/{message_id}",
        [
            ("format", "metadata"),
            ("metadataHeaders", "Subject"),
            ("metadataHeaders", "From"),
            ("metadataHeaders", "To"),
            ("metadataHeaders", "Message-ID"),
        ],
    )
    headers = {h.get("name", "").lower(): h.get("value", "") for h in (detail.get("payload") or {}).get("headers") or []}
    return {
        "id": detail.get("id"),
        "threadId": detail.get("threadId"),
        "labelIds": detail.get("labelIds") or [],
        "subject": headers.get("subject", ""),
        "from": headers.get("from", ""),
        "to": headers.get("to", ""),
        "message_id": headers.get("message-id", ""),
    }


def _html_to_text(value: str) -> str:
    import html as html_lib
    import re

    text = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", value or "")
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</(p|div|tr|li|h[1-6])>", "\n", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = html_lib.unescape(text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _part_texts(payload: dict) -> tuple[list[str], list[str]]:
    import base64 as _b64

    mime = (payload.get("mimeType") or "").lower()
    data = (payload.get("body") or {}).get("data")
    plain: list[str] = []
    htmls: list[str] = []
    if data:
        raw = _b64.urlsafe_b64decode(data + "==").decode("utf-8", errors="replace")
        if "html" in mime:
            htmls.append(raw)
        else:
            plain.append(raw)
    for part in payload.get("parts") or []:
        child_plain, child_html = _part_texts(part)
        plain.extend(child_plain)
        htmls.extend(child_html)
    return plain, htmls


def _decode_body(payload: dict) -> str:
    plain, htmls = _part_texts(payload)
    text = "\n".join(item for item in plain if item).strip()
    if text:
        return text
    html = "\n".join(item for item in htmls if item).strip()
    if html:
        return _html_to_text(html)
    return ""


def get_message_text(message_id: str) -> dict:
    detail = _api_get(f"{LIST_URL}/{message_id}", {"format": "full"})
    meta = _message_detail(message_id)
    body = _decode_body(detail.get("payload") or {})
    return {**meta, "body": body[:8000], "untrusted": True}


def current_history_id() -> str:
    token = access_token()
    if not token:
        raise ValueError("Gmail is not connected")
    profile = gmail_profile(token)
    return str(profile.get("historyId") or "")


def list_history(start_history_id: str, page_token: str = "") -> dict:
    token = access_token()
    if not token:
        raise ValueError("Gmail is not connected")
    params = {
        "startHistoryId": start_history_id,
        "historyTypes": "messageAdded",
        "maxResults": 100,
    }
    if page_token:
        params["pageToken"] = page_token
    response = httpx.get(HISTORY_URL, params=params, headers={"Authorization": f"Bearer {token}"}, timeout=30)
    payload = {}
    try:
        payload = response.json()
    except ValueError:
        payload = {}
    return {"status_code": response.status_code, "payload": payload if isinstance(payload, dict) else {}}


def get_monitor_message(message_id: str) -> dict:
    """Read a message without changing labels or marking it as read."""
    detail = _api_get(f"{LIST_URL}/{message_id}", {"format": "full"})
    headers = {h.get("name", "").lower(): h.get("value", "") for h in (detail.get("payload") or {}).get("headers") or []}
    received = None
    internal = detail.get("internalDate")
    if internal:
        try:
            received = datetime.fromtimestamp(int(internal) / 1000, tz=timezone.utc)
        except (TypeError, ValueError, OSError):
            received = None
    body = _decode_body(detail.get("payload") or {})
    return {
        "id": detail.get("id"),
        "threadId": detail.get("threadId") or "",
        "labelIds": detail.get("labelIds") or [],
        "subject": headers.get("subject", ""),
        "from": headers.get("from", ""),
        "to": headers.get("to", ""),
        "message_id": headers.get("message-id", ""),
        "snippet": (detail.get("snippet") or "")[:500],
        "body": body[:8000],
        "received_at": received,
        "untrusted": True,
        "marked_read": False,
    }


def list_message_ids(query: str, limit: int = 100) -> list[str]:
    """List Gmail ids only. Does not download bodies or change labels."""
    ids: list[str] = []
    page = ""
    remaining = max(1, min(int(limit), 500))
    while remaining > 0:
        params: dict[str, str | int] = {"q": query, "maxResults": min(100, remaining)}
        if page:
            params["pageToken"] = page
        payload = _api_get(LIST_URL, params)
        for item in payload.get("messages") or []:
            message_id = item.get("id")
            if message_id:
                ids.append(message_id)
        remaining = limit - len(ids)
        page = payload.get("nextPageToken") or ""
        if not page or not payload.get("messages"):
            break
    return ids[:limit]


def list_messages(query: str, limit: int = 10) -> list[dict]:
    payload = _api_get(LIST_URL, {"q": query, "maxResults": limit})
    messages = []
    for item in payload.get("messages") or []:
        messages.append(_message_detail(item["id"]))
    return messages


def find_sent_message(to_address: str, subject: str) -> dict | None:
    query = f'in:sent to:{to_address} subject:"{subject}"'
    for message in list_messages(query, limit=5):
        if "SENT" in (message.get("labelIds") or []) and to_address.lower() in (message.get("to") or "").lower():
            return message
    return None


def send_message(to_address: str, subject: str, body: str, cc: str = "", bcc: str = "") -> dict:
    from backend.services.test_mode import enforce_recipient

    enforce_recipient(to_address, cc=cc, bcc=bcc)
    existing = find_sent_message(to_address, subject)
    if existing:
        return {
            "status": "duplicate_prevented",
            "gmail_message_id": existing.get("id"),
            "rfc_message_id": existing.get("message_id"),
            "thread_id": existing.get("threadId") or "",
            "sent": False,
        }
    token = access_token()
    if not token:
        raise ValueError("Gmail is not connected")
    message = EmailMessage()
    record = token_record() or {}
    message["From"] = record.get("email") or "me"
    message["To"] = to_address
    message["Subject"] = subject
    message.set_content(body)
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
    response = httpx.post(SEND_URL, headers={"Authorization": f"Bearer {token}"}, json={"raw": raw}, timeout=30)
    if response.status_code not in {200, 201}:
        raise ValueError(f"Gmail send failed: HTTP {response.status_code}")
    sent = response.json()
    verified = _message_detail(sent["id"])
    labels = verified.get("labelIds") or []
    if "SENT" not in labels:
        raise ValueError("Gmail accepted the message, but it is not in SENT")
    return {
        "status": "sent",
        "gmail_message_id": verified.get("id"),
        "rfc_message_id": verified.get("message_id"),
        "thread_id": verified.get("threadId") or sent.get("threadId") or "",
        "sent": True,
    }


def setup_wizard() -> dict:
    uri = redirect_uri()
    return {
        "credentials_missing": True,
        "redirect_uri": uri,
        "scopes": list(GMAIL_SCOPES),
        "links": [
            {"label_ar": "وحدة تحكم Google Cloud", "label_en": "Google Cloud Console", "url": "https://console.cloud.google.com/"},
            {"label_ar": "تفعيل Gmail API", "label_en": "Enable Gmail API", "url": "https://console.cloud.google.com/apis/library/gmail.googleapis.com"},
            {"label_ar": "شاشة موافقة OAuth", "label_en": "OAuth consent screen", "url": "https://console.cloud.google.com/apis/credentials/consent"},
            {"label_ar": "إنشاء بيانات OAuth", "label_en": "Create OAuth credentials", "url": "https://console.cloud.google.com/apis/credentials"},
            {"label_ar": "توثيق OAuth لتطبيق ويب", "label_en": "Web OAuth documentation", "url": "https://developers.google.com/identity/protocols/oauth2/web-server"},
            {"label_ar": "نطاقات Gmail", "label_en": "Gmail scopes", "url": "https://developers.google.com/gmail/api/auth/scopes"},
        ],
        "steps_ar": [
            "افتح وحدة تحكم Google Cloud وأنشئ مشروعاً أو اختر المشروع الحالي.",
            "فعّل Gmail API من مكتبة الواجهات.",
            "في شاشة موافقة OAuth اختر External إذا كان الحساب خارج مؤسسة Google Workspace، ثم أضف حساب المسؤول كمستخدم تجريبي.",
            "أضف النطاقين فقط: gmail.readonly و gmail.send.",
            "إذا كان التطبيق في وضع Testing فأضف كل حساب Gmail سيُربط كمستخدم تجريبي.",
            "إذا كان الحساب تابعاً لـ Google Workspace فاطلب من مسؤول الجامعة توثيق التطبيق لنطاقي Gmail.",
            "أنشئ OAuth client من النوع Web application.",
            f"أضف عنوان إعادة التوجيه هذا حرفياً: {uri}",
            "افتح لوحة الإدارة عبر http://127.0.0.1:8080/admin وليس localhost.",
            "انسخ Client ID و Client secret إلى النموذج أدناه. تُحفظ القيم مشفرة داخل مجلد data ولا تدخل إلى Git.",
            "بعد الحفظ اضغط ربط حساب Gmail وأكمل موافقة Google.",
        ],
        "steps_en": [
            "Open Google Cloud Console and create or select a project.",
            "Enable the Gmail API.",
            "On the OAuth consent screen, add the administrator as a test user if the app is external.",
            "Add only the gmail.readonly and gmail.send scopes.",
            "If the app is in Testing, add every Gmail account that will connect as a test user.",
            "If the account belongs to Google Workspace, ask the university admin to trust the app for the Gmail scopes.",
            "Create a Web application OAuth client.",
            f"Add this exact redirect URI: {uri}",
            "Open the admin dashboard at http://127.0.0.1:8080/admin, not localhost.",
            "Paste the Client ID and Client secret below. They are encrypted in data/ and are not committed.",
            "After saving, use Connect Gmail and complete Google consent.",
        ],
    }
