"""Account creation, password verification, and persistent learner sessions."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import hmac
import re
import secrets

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import ApiError
from app.models import AnonymousSession, User
from app.security import issue_session, rotate_session_token


_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PBKDF2_ITERATIONS = 210_000


def normalize_email(email: str) -> str:
    normalized = str(email).strip().lower()
    if not normalized or len(normalized) > 320 or not _EMAIL.fullmatch(normalized):
        raise ApiError(422, "invalid_email", "Enter a valid email address.")
    return normalized


def validate_password(password: str) -> str:
    if len(password) < 8 or len(password) > 128:
        raise ApiError(422, "invalid_password", "Password must be between 8 and 128 characters.")
    return password


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, iterations, salt_hex, digest_hex = encoded.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        rounds = int(iterations)
        expected = bytes.fromhex(digest_hex)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), rounds)
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def _user_view(user: User) -> dict[str, object]:
    return {"id": user.id, "email": user.email, "name": user.name}


def register_account(
    db: Session, *, name: str, email: str, password: str, guest_session: AnonymousSession | None = None
) -> tuple[User, AnonymousSession, str]:
    normalized_email = normalize_email(email)
    clean_name = name.strip()
    if not clean_name:
        raise ApiError(422, "invalid_name", "Enter your name.")
    validate_password(password)
    if db.scalar(select(User).where(User.email == normalized_email)) is not None:
        raise ApiError(409, "email_taken", "An account with this email already exists. Sign in instead.")

    user = User(
        name=clean_name[:200], email=normalized_email, password_hash=hash_password(password),
        created_at=datetime.now(timezone.utc),
    )
    db.add(user)
    db.flush()
    if guest_session is not None and guest_session.user_id is None:
        guest_session.user_id = user.id
        token = rotate_session_token(db, guest_session, commit=False)
        session = guest_session
        db.commit()
        db.refresh(user)
        return user, session, token
    token, session_id = issue_session(db, user_id=user.id)
    session = db.get(AnonymousSession, session_id)
    db.refresh(user)
    return user, session, token


def authenticate_account(db: Session, *, email: str, password: str) -> tuple[User, AnonymousSession, str]:
    normalized_email = normalize_email(email)
    user = db.scalar(select(User).where(User.email == normalized_email))
    if user is None or not verify_password(password, user.password_hash):
        raise ApiError(401, "invalid_credentials", "Incorrect email or password.")
    session = db.scalar(select(AnonymousSession).where(AnonymousSession.user_id == user.id))
    if session is None:
        token, session_id = issue_session(db, user_id=user.id)
        session = db.get(AnonymousSession, session_id)
    else:
        token = rotate_session_token(db, session)
    return user, session, token


def expire_session(db: Session, session: AnonymousSession) -> None:
    session.expires_at = datetime.now(timezone.utc)
    db.commit()


def user_view(user: User) -> dict[str, object]:
    return _user_view(user)


def upsert_account(db: Session, *, email: str, password: str, name: str) -> User:
    normalized_email = normalize_email(email)
    clean_name = (name or "NexPath Student").strip()[:200] or "NexPath Student"
    validate_password(password)
    user = db.scalar(select(User).where(User.email == normalized_email))
    if user is None:
        user = User(
            name=clean_name, email=normalized_email, password_hash=hash_password(password),
            created_at=datetime.now(timezone.utc),
        )
        db.add(user)
    else:
        user.name = clean_name
        user.password_hash = hash_password(password)
    db.commit()
    db.refresh(user)
    return user



