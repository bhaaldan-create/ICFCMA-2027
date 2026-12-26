from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr
from sqlalchemy.orm import Session

from backend.audit import audit
from backend.db import get_db
from backend.models import User
from backend.security import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    check_login_rate,
    create_session_token,
    get_current_user,
    hash_password,
    new_csrf,
    permissions_for,
    require_csrf,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class RegisterIn(BaseModel):
    email: EmailStr
    password: str
    full_name: str = ""


class PasswordIn(BaseModel):
    current_password: str
    new_password: str


def _set_session(response: Response, user: User) -> str:
    csrf = new_csrf()
    token = create_session_token(user.id, csrf)
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="lax", max_age=60 * 60 * 12)
    response.set_cookie(CSRF_COOKIE, csrf, httponly=False, samesite="lax", max_age=60 * 60 * 12)
    return csrf


@router.post("/login")
def login(payload: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    check_login_rate(request.client.host if request.client else "unknown")
    user = db.query(User).filter_by(email=payload.email.lower()).first()
    if not user or not verify_password(payload.password, user.password_hash) or not user.is_active:
        raise HTTPException(status_code=401, detail="Invalid credentials")
    csrf = _set_session(response, user)
    audit(db, user.email, "login", "success")
    return {"ok": True, "csrf": csrf, "user": _public_user(user)}


@router.post("/register")
def register(payload: RegisterIn, response: Response, db: Session = Depends(get_db)):
    if len(payload.password) < 10:
        raise HTTPException(status_code=400, detail="Password must be at least 10 characters")
    email = payload.email.lower()
    if db.query(User).filter_by(email=email).first():
        raise HTTPException(status_code=409, detail="Email already registered")
    user = User(
        email=email,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        role="author",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    csrf = _set_session(response, user)
    audit(db, user.email, "register", "author")
    return {"ok": True, "csrf": csrf, "user": _public_user(user)}


@router.post("/logout")
def logout(request: Request, response: Response, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_csrf(request)
    response.delete_cookie(SESSION_COOKIE)
    response.delete_cookie(CSRF_COOKIE)
    audit(db, user.email, "logout", "")
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(get_current_user)):
    return {"user": _public_user(user)}


@router.post("/password")
def change_password(
    payload: PasswordIn,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    if not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    if len(payload.new_password) < 10:
        raise HTTPException(status_code=400, detail="Password must be at least 10 characters")
    user.password_hash = hash_password(payload.new_password)
    db.commit()
    audit(db, user.email, "password_change", "")
    return {"ok": True}


def _public_user(user: User) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
        "orcid": user.orcid,
        "permissions": sorted(permissions_for(user.role)),
    }
