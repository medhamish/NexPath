"""Persistence and lifecycle operations for generated roadmap versions."""

from __future__ import annotations

from datetime import datetime, timezone
import math
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session
from pydantic import ValidationError

from app.catalog import ROLES, resolve_skill
from app.errors import ApiError
from app.models import AnonymousSession, RoadmapPlanRecord, RoadmapStepRecord
from app.roadmap_service import build_roadmap
from app.schemas import RoadmapPlan, RoadmapStepEditRequest
from app.state import read_state


def _owned_plan(db: Session, session_id: UUID, plan_id: UUID) -> RoadmapPlanRecord:
    plan = db.scalar(select(RoadmapPlanRecord).where(
        RoadmapPlanRecord.id == plan_id, RoadmapPlanRecord.session_id == session_id
    ))
    if plan is None:
        raise ApiError(404, "roadmap_not_found", "Roadmap not found.")
    return plan


def _validated_payload(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return RoadmapPlan.model_validate(payload).model_dump(mode="json")
    except ValidationError as exc:
        raise ApiError(422, "invalid_roadmap", "The roadmap does not satisfy the plan constraints.") from exc


def current_roadmap(db: Session, session_id: UUID, role_id: str) -> dict[str, Any] | None:
    row = db.scalar(
        select(RoadmapPlanRecord)
        .where(
            RoadmapPlanRecord.session_id == session_id,
            RoadmapPlanRecord.role_id == role_id,
            RoadmapPlanRecord.status != "superseded",
        )
        .order_by(RoadmapPlanRecord.version.desc())
    )
    return _validated_payload(row.payload) if row else None


def roadmap_history(db: Session, session_id: UUID, role_id: str) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(RoadmapPlanRecord)
        .where(RoadmapPlanRecord.session_id == session_id, RoadmapPlanRecord.role_id == role_id)
        .order_by(RoadmapPlanRecord.version.desc())
    ).all()
    return [_validated_payload(row.payload) for row in rows]


def _legacy_completions(state: dict[str, Any], role_title: str, role_id: str) -> set[str]:
    completed: set[str] = set()
    role_done = state.get("roadmapDone") or {}
    for key, is_done in role_done.items():
        if not is_done or "|" not in key:
            continue
        old_role, old_step = key.split("|", 1)
        if old_role not in {role_title, role_id}:
            continue
        if old_step.startswith("skill-") or old_step.startswith("nice-"):
            skill = resolve_skill(old_step.split("-", 1)[1])
            if skill:
                completed.update({f"learn:{skill['skillId']}", f"practice:{skill['skillId']}"})
        elif old_step == "project":
            completed.add(f"portfolio:{role_id}")
    return completed


def generate_roadmap(
    db: Session, session: AnonymousSession, role_id: str
) -> dict[str, Any]:
    role = ROLES.get(role_id)
    if role is None:
        raise ApiError(422, "unknown_role", "Choose a role from the NexPath catalog.")
    state = read_state(db, session.id)
    profile = dict(state.get("profile") or {})
    prefs = state.get("roadmapPrefs") or {}
    if prefs.get("weeklyHours") is not None:
        profile["weeklyHours"] = prefs["weeklyHours"]
    if "targetWeeks" in prefs or "targetDate" in prefs:
        profile.pop("targetWeeks", None)
        profile.pop("targetDate", None)
        if prefs.get("targetWeeks") is not None:
            profile["targetWeeks"] = prefs["targetWeeks"]
        if prefs.get("targetDate") is not None:
            profile["targetDate"] = prefs["targetDate"]
    previous = db.scalars(
        select(RoadmapPlanRecord)
        .where(RoadmapPlanRecord.session_id == session.id, RoadmapPlanRecord.role_id == role_id)
        .order_by(RoadmapPlanRecord.version.desc())
    ).all()
    completed = _legacy_completions(state, role["title"], role_id)
    completed_at: dict[str, str | None] = {}
    for row in previous:
        for step in db.scalars(select(RoadmapStepRecord).where(
            RoadmapStepRecord.plan_id == row.id,
            RoadmapStepRecord.completed.is_(True),
        )).all():
            completed.add(step.step_id)
            completed_at.setdefault(step.step_id, step.completed_at.isoformat() if step.completed_at else None)
    version = max((row.version for row in previous), default=0) + 1
    for row in previous:
        if row.status == "draft":
            row.status = "superseded"
            row.payload = {**row.payload, "status": "superseded"}

    plan_id = uuid4()
    payload = build_roadmap(
        role_id=role_id,
        profile=profile,
        state=state,
        version=version,
        plan_id=plan_id,
        completed_step_ids=completed,
        completed_at_by_step=completed_at,
    )
    payload = _validated_payload(payload)
    plan = RoadmapPlanRecord(
        id=plan_id, session_id=session.id, role_id=role_id, version=version,
        status="draft", payload=payload,
    )
    db.add(plan)
    for position, step in enumerate(payload["steps"]):
        db.add(RoadmapStepRecord(
            plan_id=plan_id,
            step_id=step["stepId"],
            position=position,
            payload=step,
            completed=step["completed"],
            completed_at=datetime.fromisoformat(step["completedAt"]) if step["completedAt"] else None,
        ))
    db.commit()
    return payload


def accept_roadmap(db: Session, session_id: UUID, plan_id: UUID) -> dict[str, Any]:
    plan = _owned_plan(db, session_id, plan_id)
    if plan.status == "superseded":
        raise ApiError(409, "roadmap_superseded", "Generate a new roadmap before accepting this version.")
    if plan.status != "accepted":
        older = db.scalars(select(RoadmapPlanRecord).where(
            RoadmapPlanRecord.session_id == session_id,
            RoadmapPlanRecord.role_id == plan.role_id,
            RoadmapPlanRecord.status == "accepted",
            RoadmapPlanRecord.id != plan.id,
        )).all()
        for row in older:
            row.status = "superseded"
            row.payload = {**row.payload, "status": "superseded"}
        plan.status = "accepted"
        plan.accepted_at = datetime.now(timezone.utc)
        plan.payload = {**plan.payload, "status": "accepted"}
        db.commit()
    return _validated_payload(plan.payload)


def edit_roadmap_step(
    db: Session,
    session_id: UUID,
    plan_id: UUID,
    step_id: str,
    changes: RoadmapStepEditRequest,
) -> dict[str, Any]:
    plan = _owned_plan(db, session_id, plan_id)
    if plan.status != "draft":
        raise ApiError(409, "roadmap_not_editable", "Only a draft roadmap can be edited. Generate a new version first.")
    row = db.get(RoadmapStepRecord, {"plan_id": plan_id, "step_id": step_id})
    if row is None:
        raise ApiError(404, "roadmap_step_not_found", "Roadmap step not found.")
    step = dict(row.payload)
    step.update({key: value for key, value in changes.model_dump(exclude_unset=True).items() if value is not None})
    validated_step = _validated_payload({
        **plan.payload,
        "steps": [step if item["stepId"] == step_id else item for item in plan.payload["steps"]],
    })
    _recalculate_fit(validated_step)
    plan.payload = validated_step
    updated = next(item for item in validated_step["steps"] if item["stepId"] == step_id)
    row.payload = updated
    row.position = next(index for index, item in enumerate(validated_step["steps"]) if item["stepId"] == step_id)
    db.commit()
    return validated_step


def _recalculate_fit(payload: dict[str, Any]) -> None:
    steps = payload["steps"]
    payload["totalEffortMinMinutes"] = sum(step["effortMinMinutes"] for step in steps)
    payload["totalEffortMaxMinutes"] = sum(step["effortMaxMinutes"] for step in steps)
    payload["estimatedWeeks"] = max(1, math.ceil(payload["totalEffortMaxMinutes"] / (payload["weeklyHours"] * 60)))
    available_hours = payload.get("availableHours")
    if available_hours is None:
        payload["fitStatus"] = "no_horizon"
        payload["fitMessage"] = f"Estimated effort is {payload['estimatedWeeks']} weeks at {payload['weeklyHours']:g} study hours per week. Set a target horizon to check fit."
    elif payload["totalEffortMaxMinutes"] <= available_hours * 60:
        payload["fitStatus"] = "fits"
        payload["fitMessage"] = f"The estimated effort fits within your {payload['availableWeeks']}-week target at {payload['weeklyHours']:g} hours per week."
    else:
        payload["fitStatus"] = "exceeds_horizon"
        payload["fitMessage"] = f"This plan is estimated at {payload['estimatedWeeks']} weeks, longer than your {payload['availableWeeks']}-week target. Add study hours, extend the horizon, or reduce the scope."


def set_step_completion(
    db: Session, session_id: UUID, plan_id: UUID, step_id: str, completed: bool
) -> dict[str, Any]:
    plan = _owned_plan(db, session_id, plan_id)
    if plan.status != "accepted":
        raise ApiError(409, "roadmap_not_accepted", "Accept this roadmap before tracking step progress.")
    row = db.get(RoadmapStepRecord, {"plan_id": plan_id, "step_id": step_id})
    if row is None:
        raise ApiError(404, "roadmap_step_not_found", "Roadmap step not found.")
    row.completed = completed
    row.completed_at = datetime.now(timezone.utc) if completed else None
    updated_step = {**row.payload, "completed": completed, "completedAt": row.completed_at.isoformat() if row.completed_at else None}
    row.payload = updated_step
    payload = dict(plan.payload)
    payload["steps"] = [updated_step if item["stepId"] == step_id else item for item in payload["steps"]]
    plan.payload = payload
    db.commit()
    return _validated_payload(payload)
