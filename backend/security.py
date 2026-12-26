from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
from fastapi import Depends, HTTPException, Request, status
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.db import get_db
from backend.models import User

ROLE_PERMISSIONS = {
    "admin": {
        "admin",
        "cms",
        "committees",
        "users",
        "submissions",
        "reviews",
        "integrity",
        "integrations",
        "publishers",
        "backups",
        "mcp",
        "email",
        "approvals",
        "automation",
    },
    "organizer": {"cms", "committees", "submissions", "email", "integrations"},
    "scientific_chair": {"committees", "submissions", "reviews", "integrity", "publishers"},
    "reviewer": {"reviews"},
    "author": {"submit"},
    "publisher": {"publishers"},
}

SESSION_COOKIE = "icfcma_session"
CSRF_COOKIE = "icfcma_csrf"


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def hash_token(token: str) -> str:
    secret = get_settings().secret_key.encode("utf-8")
    return hmac.new(secret, token.encode("utf-8"), hashlib.sha256).hexdigest()


def serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_settings().secret_key, salt="icfcma-session")


def create_session_token(user_id: int, csrf: str) -> str:
    return serializer().dumps({"uid": user_id, "csrf": csrf})


def read_session_token(token: str, max_age: int = 60 * 60 * 12) -> dict | None:
    try:
        return serializer().loads(token, max_age=max_age)
    except BadSignature:
        return None


def new_csrf() -> str:
    return secrets.token_urlsafe(24)


def new_secret() -> str:
    return secrets.token_urlsafe(32)


def permissions_for(role: str) -> set[str]:
    return set(ROLE_PERMISSIONS.get(role, set()))


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    payload = read_session_token(token)
    if not payload:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid session")
    user = db.get(User, payload.get("uid"))
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Inactive user")
    request.state.csrf = payload.get("csrf")
    return user


def get_optional_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    payload = read_session_token(token)
    if not payload:
        return None
    user = db.get(User, payload.get("uid"))
    if not user or not user.is_active:
        return None
    request.state.csrf = payload.get("csrf")
    return user


def require_permission(permission: str):
    def _inner(user: User = Depends(get_current_user)) -> User:
        if permission not in permissions_for(user.role) and user.role != "admin":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Permission denied")
        return user

    return _inner


def require_csrf(request: Request) -> None:
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    cookie = request.cookies.get(CSRF_COOKIE, "")
    header = request.headers.get("X-CSRF-Token", "")
    session_csrf = getattr(request.state, "csrf", "")
    if not cookie or not header or cookie != header or (session_csrf and cookie != session_csrf):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF validation failed")


_login_attempts: dict[str, list[datetime]] = {}


def reset_login_rate() -> None:
    _login_attempts.clear()


def check_login_rate(ip: str, limit: int = 8, window_minutes: int = 15) -> None:
    now = datetime.now(timezone.utc)
    window = now - timedelta(minutes=window_minutes)
    attempts = [t for t in _login_attempts.get(ip, []) if t > window]
    if len(attempts) >= limit:
        raise HTTPException(status_code=429, detail="Too many login attempts")
    attempts.append(now)
    _login_attempts[ip] = attempts
