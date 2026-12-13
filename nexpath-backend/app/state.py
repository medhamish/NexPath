from __future__ import annotations

from typing import Any
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.errors import ApiError
from app.models import AppState
from app.schemas import PrototypeSkillMatch, ResumeAnalysis, StateKey, StudentProfile


def validate_value(key: StateKey, value: Any) -> Any:
    if key == StateKey.PROFILE:
        try:
            return StudentProfile.model_validate(value).model_dump(mode="json")
        except ValidationError as exc:
            raise ApiError(422, "invalid_state", "Profile data is invalid.", [
                {"path": ".".join(map(str, item["loc"])), "message": item["msg"]}
                for item in exc.errors()
            ]) from exc

    if key == StateKey.RESUME:
        if value is None:
            return None
        try:
            return ResumeAnalysis.model_validate(value).model_dump(mode="json", exclude_none=True)
        except ValidationError as exc:
            raise ApiError(422, "invalid_state", "Resume analysis data is invalid.", [
                {"path": ".".join(map(str, item["loc"])), "message": item["msg"]}
                for item in exc.errors()
            ]) from exc

    if key == StateKey.MATCH:
        if value is None:
            return None
        try:
            return PrototypeSkillMatch.model_validate(value).model_dump(mode="json", exclude_none=True)
        except ValidationError as exc:
            raise ApiError(422, "invalid_state", "Skill match data is invalid.", [
                {"path": ".".join(map(str, item["loc"])), "message": item["msg"]}
                for item in exc.errors()
            ]) from exc

    if key in {StateKey.RESUME, StateKey.MATCH, StateKey.INTERVIEW}:
        if value is not None and not isinstance(value, dict):
            raise ApiError(422, "invalid_state", f"State value for '{key.value}' must be an object or null.")
    elif key in {StateKey.ACTIVITY, StateKey.TASKS, StateKey.MENTOR_CHAT}:
        if not isinstance(value, list):
            raise ApiError(422, "invalid_state", f"State value for '{key.value}' must be a list.")
    elif key == StateKey.NOTIFS_READ and not isinstance(value, bool):
        raise ApiError(422, "invalid_state", "State value for 'notifsRead' must be a boolean.")
    elif key == StateKey.SKILL_ROLE and value is not None and value not in {
        "Full-stack developer", "Frontend developer", "Backend developer", "Data analyst",
        "Data scientist / ML engineer", "DevOps / cloud engineer",
    }:
        raise ApiError(422, "invalid_state", "State value for 'skillRole' is not in the supported role catalog.")
    elif key == StateKey.ROADMAP_DONE and not isinstance(value, dict):
        raise ApiError(422, "invalid_state", "State value for 'roadmapDone' must be an object.")
    return value


def read_state(db: Session, session_id: UUID) -> dict[str, Any]:
    rows = db.scalars(select(AppState).where(AppState.session_id == session_id)).all()
    return {row.key: row.value for row in rows}


def write_state(db: Session, session_id: UUID, key: StateKey, value: Any) -> Any:
    clean_value = validate_value(key, value)
    row = db.get(AppState, {"session_id": session_id, "key": key.value})
    if row is None:
        row = AppState(session_id=session_id, key=key.value, value=clean_value)
        db.add(row)
    else:
        row.value = clean_value
    db.commit()
    return clean_value


def clear_state(db: Session, session_id: UUID) -> None:
    db.execute(delete(AppState).where(AppState.session_id == session_id))
    db.commit()
