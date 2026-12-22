from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..audit import audit
from ..config import settings
from ..db import get_db
from ..models import Role, User
from ..security import (
    cookie_for_role,
    create_session,
    current_user,
    destroy_session,
    hash_password,
    requested_cookies,
    verify_password,
)
from .serializers import student_out, user_out

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginIn(BaseModel):
    email: str
    password: str


class RegisterIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=255)
    password: str = Field(min_length=8, max_length=200)


def _set_cookie(resp: Response, user: User, token: str) -> None:
    resp.set_cookie(cookie_for_role(user.role), token, httponly=True, samesite="lax", secure=settings.cookie_secure,
                    max_age=settings.session_hours * 3600, path="/")


@router.post("/login")
def login(body: LoginIn, response: Response, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(func.lower(User.email) == body.email.strip().lower()))
    if not user or not user.is_active or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Incorrect email or password.")
    token = create_session(db, user)
    _set_cookie(response, user, token)
    audit(db, user_id=user.id, action="auth.login", entity_type="user", entity_id=user.id)
    db.commit()
    return {"user": user_out(user)}


@router.post("/register")
def register(body: RegisterIn, response: Response, db: Session = Depends(get_db)):
    """Teacher self-registration (disable with ALLOW_TEACHER_SIGNUP=false). Students are created by teachers."""
    if not settings.allow_self_signup:
        raise HTTPException(403, "Registration is disabled.")
    if db.scalar(select(User).where(func.lower(User.email) == body.email.lower())):
        raise HTTPException(409, "An account with this email already exists.")
    user = User(email=body.email.lower(), name=body.name.strip(), role=Role.teacher.value,
                password_hash=hash_password(body.password))
    db.add(user)
    db.commit()
    _set_cookie(response, user, create_session(db, user))
    return {"user": user_out(user)}


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    for name in requested_cookies(request):
        destroy_session(db, request.cookies.get(name))
        response.delete_cookie(name, path="/")
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(current_user)):
    out = {"user": user_out(user)}
    if user.role == Role.student.value:
        out["student"] = student_out(user.student_profile)
    return out


class PasswordIn(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=200)


@router.post("/password")
def change_password(body: PasswordIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(400, "Current password is incorrect.")
    user.password_hash = hash_password(body.new_password)
    db.merge(user)
    audit(db, user_id=user.id, action="auth.password_change", entity_type="user", entity_id=user.id)
    db.commit()
    return {"ok": True}


def _model_label() -> str | None:
    name = settings.model_provider.lower()
    if settings.is_mock_provider:
        return None
    if name in ("claude_cli", "claude-cli"):
        return f"{settings.claude_cli_model} (Claude CLI, effort {settings.claude_cli_effort})"
    if name in ("llamacpp", "llama.cpp", "llama_cpp"):
        return f"{settings.llamacpp_model or 'local model'} (llama.cpp)"
    return settings.model_name


@router.get("/config")
def public_config():
    """What the UI needs to label demo mode honestly."""
    return {
        "provider": settings.model_provider,
        "model": _model_label(),
        "demo_mode": settings.is_mock_provider,
        "ocr_engine": settings.ocr_engine,
        "allow_signup": settings.allow_self_signup,
        "max_upload_mb": settings.max_upload_mb,
    }
