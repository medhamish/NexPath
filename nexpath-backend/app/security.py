from __future__ import annotations

import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.errors import ApiError
from app.models import AnonymousSession


_BEARER_TOKEN = re.compile(r"^Bearer ([a-f0-9]{64})$")


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def _expiry_for(user_id: UUID | None) -> datetime:
    days = 365 if user_id is not None else 90
    return datetime.now(timezone.utc) + timedelta(days=days)


def issue_session(db: Session, *, user_id: UUID | None = None, commit: bool = True) -> tuple[str, UUID]:
    token = secrets.token_hex(32)
    now = datetime.now(timezone.utc)
    record = AnonymousSession(
        token_hash=hash_token(token), user_id=user_id, created_at=now, expires_at=_expiry_for(user_id)
    )
    db.add(record)
    if commit:
        db.commit()
        db.refresh(record)
    else:
        db.flush()
    return token, record.id


def rotate_session_token(db: Session, record: AnonymousSession, *, commit: bool = True) -> str:
    token = secrets.token_hex(32)
    record.token_hash = hash_token(token)
    record.expires_at = _expiry_for(record.user_id)
    if commit:
        db.commit()
        db.refresh(record)
    else:
        db.flush()
    return token


def current_session(
    authorization: Annotated[str | None, Header()] = None,
    db: Session = Depends(get_db),
) -> AnonymousSession:
    match = _BEARER_TOKEN.fullmatch(authorization or "")
    if not match:
        raise ApiError(401, "unauthorized", "A valid NexPath bearer session is required.")
    record = db.scalar(select(AnonymousSession).where(AnonymousSession.token_hash == hash_token(match.group(1))))
    expires_at = record.expires_at if record and record.expires_at.tzinfo else (
        record.expires_at.replace(tzinfo=timezone.utc) if record else None
    )
    if record is None or expires_at <= datetime.now(timezone.utc):
        raise ApiError(401, "unauthorized", "The NexPath session is invalid or has expired.")
    return record
