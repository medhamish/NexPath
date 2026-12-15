from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.errors import ApiError
from app.catalog import ROLES, SKILLS, resolve_skill
from app.models import AppState, CalendarTaskRecord, InterviewRecord, RoadmapPlanRecord, RoadmapStepRecord
from app.schemas import (
    CalendarTask, MentorMessage, PrototypeSkillMatch, ResumeAnalysis, RoadmapPreferences,
    SkillEvidence, SkillMatch, StateKey, StudentProfile,
)


def validate_value(key: StateKey, value: Any) -> Any:
    if key == StateKey.PROFILE:
        try:
            return StudentProfile.model_validate(value).model_dump(mode="json", exclude_none=True)
        except ValidationError as exc:
            raise ApiError(422, "invalid_state", "Profile data is invalid.", [
                {"path": ".".join(map(str, item["loc"])), "message": item["msg"]}
                for item in exc.errors()
            ]) from exc

    if key == StateKey.ROADMAP_PREFS:
        if value is None:
            return None
        try:
            parsed = RoadmapPreferences.model_validate(value)
            if parsed.roleId is not None and parsed.roleId not in ROLES:
                raise ApiError(422, "invalid_state", "Roadmap preferences contain an unknown role ID.", [
                    {"roleId": parsed.roleId}
                ])
            return parsed.model_dump(mode="json", exclude_unset=True)
        except ValidationError as exc:
            raise ApiError(422, "invalid_state", "Roadmap preferences are invalid.", [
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

    if key == StateKey.TASKS:
        try:
            return [CalendarTask.model_validate(item).model_dump(mode="json") for item in value]
        except (ValidationError, TypeError) as exc:
            raise ApiError(422, "invalid_state", "Calendar task data is invalid.") from exc

    if key == StateKey.MENTOR_CHAT:
        try:
            if not isinstance(value, list):
                raise ValueError("Mentor history must be a list.")
            value = value[-20:]
            return [MentorMessage.model_validate(item).model_dump(mode="json") for item in value]
        except (ValidationError, TypeError, ValueError) as exc:
            raise ApiError(422, "invalid_state", "Mentor conversation data is invalid or exceeds its retention limit.") from exc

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
        if row.key == StateKey.TASKS.value and isinstance(value, list):
            normalized = validate_value(StateKey.TASKS, value)
            _sync_calendar_tasks(db, session_id, normalized)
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
    if key == StateKey.TASKS:
        _sync_calendar_tasks(db, session_id, clean_value)
    db.commit()
    return clean_value


def clear_state(db: Session, session_id: UUID) -> None:
    db.execute(delete(AppState).where(AppState.session_id == session_id))
    db.execute(delete(InterviewRecord).where(InterviewRecord.session_id == session_id))
    db.execute(delete(CalendarTaskRecord).where(CalendarTaskRecord.session_id == session_id))
    db.execute(delete(RoadmapPlanRecord).where(RoadmapPlanRecord.session_id == session_id))
    db.commit()


def _sync_calendar_tasks(db: Session, session_id: UUID, tasks: list[dict[str, Any]]) -> None:
    existing = {
        item.task_id: item
        for item in db.scalars(select(CalendarTaskRecord).where(CalendarTaskRecord.session_id == session_id)).all()
    }
    requested_ids = {task["id"] for task in tasks}
    for task_id in existing.keys() - requested_ids:
        db.delete(existing[task_id])

    for task in tasks:
        record = existing.get(task["id"])
        plan_id = task.get("roadmapPlanId")
        step_id = None
        if task.get("roadmapKey"):
            step_id = task["roadmapKey"].split("|")[-1]
        if plan_id:
            plan_uuid = UUID(plan_id)
            plan = db.scalar(select(RoadmapPlanRecord).where(
                RoadmapPlanRecord.id == plan_uuid, RoadmapPlanRecord.session_id == session_id
            ))
            step = db.get(RoadmapStepRecord, {"plan_id": plan_uuid, "step_id": step_id}) if step_id else None
            if plan is None or step is None:
                raise ApiError(422, "invalid_task_link", "Calendar task links must reference a step in one of your roadmap plans.")
        else:
            plan_uuid = None
        if record is None:
            record = CalendarTaskRecord(
                session_id=session_id, task_id=task["id"], due_date=date.fromisoformat(task["date"])
            )
            db.add(record)
        record.due_date = date.fromisoformat(task["date"])
        record.roadmap_plan_id = plan_uuid
        record.roadmap_step_id = step_id if plan_uuid else None
        record.completed = task["done"]
        record.payload = task
