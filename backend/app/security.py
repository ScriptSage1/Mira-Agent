"""Authentication, sessions and authorisation guards.

* Passwords: scrypt (stdlib) with a per-user random salt.
* Sessions: random opaque token in an HttpOnly, SameSite=Lax cookie; only its SHA-256 is stored.
  Teachers (and admins) and students use separate cookies, so one browser can hold one of each at once.
* CSRF: state-changing requests must carry the ``X-Requested-With: MiraAgent`` header, which a
  cross-site form cannot set without a CORS preflight (and no CORS origins are allowed).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import AuthSession, Exam, Role, Student, Submission, User

TEACHER_COOKIE = "pe_session_teacher"
STUDENT_COOKIE = "pe_session_student"
SESSION_COOKIES = (TEACHER_COOKIE, STUDENT_COOKIE)
# Sent by the UI to say which of the two sessions a tab is using. It only selects a cookie; it grants nothing.
SESSION_ROLE_HEADER = "x-session-role"
CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "MiraAgent"

_SCRYPT = dict(n=2**14, r=8, p=1, dklen=32)


def hash_password(password: str) -> str:
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters.")
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(digest).decode()


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt_b64, digest_b64 = stored.split("$")
        if scheme != "scrypt":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(digest_b64)
    except ValueError:
        return False
    actual = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return hmac.compare_digest(actual, expected)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(db: Session, user: User) -> str:
    token = secrets.token_urlsafe(32)
    db.add(AuthSession(
        token_hash=_token_hash(token),
        user_id=user.id,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=settings.session_hours),
    ))
    db.commit()
    return token


def destroy_session(db: Session, token: str | None) -> None:
    if not token:
        return
    sess = db.get(AuthSession, _token_hash(token))
    if sess:
        db.delete(sess)
        db.commit()


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def cookie_for_role(role: str) -> str:
    return STUDENT_COOKIE if role == Role.student.value else TEACHER_COOKIE


def requested_cookies(request: Request) -> tuple[str, ...]:
    """The session cookies this request refers to: the tab's own if it names a role, otherwise either."""
    role = request.headers.get(SESSION_ROLE_HEADER)
    return (cookie_for_role(role),) if role else SESSION_COOKIES


def _user_from_cookies(request: Request, db: Session, cookies: tuple[str, ...]) -> User:
    """The user of the first cookie holding a valid session."""
    error: HTTPException | None = None
    for name in cookies:
        if name not in request.cookies:
            continue
        try:
            return _user_from_token(request, db, request.cookies[name])
        except HTTPException as e:
            if e.status_code != status.HTTP_401_UNAUTHORIZED:
                raise
            error = error or e
    raise error or HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in.")


def _user_from_token(request: Request, db: Session, token: str) -> User:
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in.")
    sess = db.get(AuthSession, _token_hash(token))
    if not sess or _aware(sess.expires_at) < datetime.now(timezone.utc):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired. Please sign in again.")
    user = db.get(User, sess.user_id)
    if not user or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Account disabled.")
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get(CSRF_HEADER) != CSRF_VALUE:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing anti-forgery header.")
    return user


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    return _user_from_cookies(request, db, requested_cookies(request))


# The role guards try their own cookie first, so plain links and images (which cannot send a header) use the right
# session. Falling back to the other cookie keeps "wrong role" a 403 rather than a 401.
def require_teacher(request: Request, db: Session = Depends(get_db)) -> User:
    user = _user_from_cookies(request, db, (TEACHER_COOKIE, STUDENT_COOKIE))
    if user.role not in (Role.teacher.value, Role.admin.value):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Teacher access required.")
    return user


def require_student(request: Request, db: Session = Depends(get_db)) -> User:
    user = _user_from_cookies(request, db, (STUDENT_COOKIE, TEACHER_COOKIE))
    if user.role != Role.student.value:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Student access required.")
    return user


def get_exam_for_teacher(db: Session, exam_id: str, user: User) -> Exam:
    """Examination-level authorisation: only the owner (or an admin) may see or change an exam.

    Returns 404 for exams the user may not see so that their existence is not disclosed.
    """
    exam = db.get(Exam, exam_id)
    if not exam or (exam.owner_id != user.id and user.role != Role.admin.value):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Examination not found.")
    return exam


def get_submission_for_teacher(db: Session, submission_id: str, user: User) -> Submission:
    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Script not found.")
    get_exam_for_teacher(db, sub.exam_id, user)
    return sub


def student_record_for(db: Session, user: User) -> Student:
    st = db.scalar(select(Student).where(Student.user_id == user.id))
    if not st:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "No student record is linked to this account.")
    return st
