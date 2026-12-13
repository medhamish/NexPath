from __future__ import annotations

from typing import Any
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.errors import ApiError
from app.catalog import ROLES, SKILLS, resolve_skill
from app.models import AppState
from app.schemas import PrototypeSkillMatch, ResumeAnalysis, SkillEvidence, SkillMatch, StateKey, StudentProfile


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
            parsed = ResumeAnalysis.model_validate(value)
            if not parsed.evidence:
                for names in parsed.skills.values():
                    for name in names:
                        skill = resolve_skill(name)
                        if skill:
                            parsed.evidence.append(SkillEvidence(
                                skillId=skill["skillId"], name=skill["name"], status="present",
                                confidence=0.5,
                                evidence="Imported from an earlier analysis; no source excerpt is available.",
                                source="resume",
                            ))
            unknown = sorted({row.skillId for row in parsed.evidence} - SKILLS.keys())
            if unknown:
                raise ApiError(422, "invalid_state", "Resume evidence contains unknown catalog skill IDs.", [
                    {"skillId": item} for item in unknown
                ])
            ids = [row.skillId for row in parsed.evidence]
            if len(ids) != len(set(ids)):
                raise ApiError(422, "invalid_state", "Resume evidence must contain at most one item per catalog skill.")
            canonical_skills: dict[str, list[str]] = {}
            for row in parsed.evidence:
                catalog_skill = SKILLS[row.skillId]
                row.name = catalog_skill["name"]
                if row.status == "present":
                    canonical_skills.setdefault(catalog_skill["category"], []).append(catalog_skill["name"])
            parsed.skills = canonical_skills
            return parsed.model_dump(mode="json", exclude_none=True)
        except ValidationError as exc:
            raise ApiError(422, "invalid_state", "Resume analysis data is invalid.", [
                {"path": ".".join(map(str, item["loc"])), "message": item["msg"]}
                for item in exc.errors()
            ]) from exc

    if key == StateKey.MATCH:
        if value is None:
            return None
        try:
            try:
                return SkillMatch.model_validate(value).model_dump(mode="json", exclude_none=True)
            except ValidationError:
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
        role["title"] for role in ROLES.values()
    }:
        raise ApiError(422, "invalid_state", "State value for 'skillRole' is not in the supported role catalog.")
    elif key == StateKey.ROADMAP_DONE and not isinstance(value, dict):
        raise ApiError(422, "invalid_state", "State value for 'roadmapDone' must be an object.")
    return value


def read_state(db: Session, session_id: UUID) -> dict[str, Any]:
    rows = db.scalars(select(AppState).where(AppState.session_id == session_id)).all()
    state = {}
    migrated = False
    for row in rows:
        value = row.value
        if row.key == StateKey.RESUME.value and isinstance(value, dict):
            normalized = validate_value(StateKey.RESUME, value)
            if normalized != value:
                row.value = normalized
                value = normalized
                migrated = True
        state[row.key] = value
    if migrated:
        db.commit()
    return state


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
